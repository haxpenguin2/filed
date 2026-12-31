import hashlib
import unittest

from filed import security


class PasswordHashingTests(unittest.TestCase):
    def test_new_hashes_are_scrypt_tagged_and_verify(self):
        salt, digest = security.hash_password("correct horse battery staple")
        self.assertTrue(salt.startswith(security.SCRYPT_TAG))
        self.assertEqual(len(digest), 32)
        self.assertEqual(security.verify_password("correct horse battery staple", salt, digest), (True, False))
        self.assertEqual(security.verify_password("wrong", salt, digest), (False, False))

    def test_salts_are_unique(self):
        self.assertNotEqual(security.hash_password("same password!!")[0], security.hash_password("same password!!")[0])

    def test_legacy_pbkdf2_still_verifies_and_requests_upgrade(self):
        salt = bytes(range(16))
        digest = hashlib.pbkdf2_hmac("sha256", b"old password 123", salt, 310_000, dklen=32)
        self.assertEqual(security.verify_password("old password 123", salt, digest), (True, True))
        self.assertEqual(security.verify_password("nope", salt, digest), (False, False))

    def test_memoryview_and_bytes_inputs_work(self):
        salt, digest = security.hash_password("memoryview-test-pw")
        self.assertTrue(security.verify_password("memoryview-test-pw", memoryview(salt), memoryview(digest))[0])

    def test_burn_time_runs_without_error(self):
        security.burn_password_time("anything")


class PasswordPolicyTests(unittest.TestCase):
    def test_accepts_a_reasonable_passphrase(self):
        self.assertIsNone(security.password_problem("tangerine-lamp-47-harbor", "alice"))

    def test_rejections(self):
        self.assertIn("12", security.password_problem("short1"))
        self.assertIn("common", security.password_problem("password1234"))
        self.assertIn("variety", security.password_problem("aaaaaaaaaaaaaa"))
        self.assertIn("username", security.password_problem("my-alice-secret-99", "alice"))
        self.assertIn("12", security.password_problem("x" * 300))


class ReservedNameTests(unittest.TestCase):
    def test_lookalikes_collapse(self):
        for name in ("admin", "Admin", "adm1n", "ADM_IN", "r00t", "Root", "EVERYONE", "suPerUser", "sys_admin"):
            self.assertTrue(security.is_reserved_username(name), name)

    def test_configured_superusers_are_reserved(self):
        self.assertFalse(security.is_reserved_username("alice"))
        self.assertTrue(security.is_reserved_username("alice", extra=["alice"]))
        self.assertTrue(security.is_reserved_username("a1ice", extra=["alice"]))
        self.assertTrue(security.is_reserved_username("AL_ICE", extra=["alice"]))

    def test_ordinary_names_pass(self):
        for name in ("bob", "carol_99", "dave", "maria"):
            self.assertFalse(security.is_reserved_username(name, extra=["alice"]), name)


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class LoginThrottleTests(unittest.TestCase):
    def make(self, **kwargs):
        clock = FakeClock()
        return security.LoginThrottle(clock=clock, **kwargs), clock

    def test_free_failures_then_exponential_backoff(self):
        throttle, clock = self.make(free_failures=3, base_delay=10, max_delay=100)
        for _ in range(2):
            throttle.record_failure("k")
        self.assertEqual(throttle.retry_after("k"), 0)
        throttle.record_failure("k")            # 3rd failure -> 10 s
        self.assertEqual(throttle.retry_after("k"), 10)
        clock.now += 11
        self.assertEqual(throttle.retry_after("k"), 0)
        throttle.record_failure("k")            # 4th -> 20 s
        self.assertEqual(throttle.retry_after("k"), 20)
        for _ in range(10):
            throttle.record_failure("k")
        self.assertEqual(throttle.retry_after("k"), 100)   # capped

    def test_success_resets_and_keys_are_independent(self):
        throttle, _ = self.make(free_failures=1, base_delay=30)
        throttle.record_failure("a", "b")
        self.assertGreater(throttle.retry_after("a"), 0)
        throttle.record_success("a")
        self.assertEqual(throttle.retry_after("a"), 0)
        self.assertGreater(throttle.retry_after("b"), 0)
        self.assertGreater(throttle.retry_after("a", "b"), 0)
        self.assertEqual(throttle.retry_after("c"), 0)

    def test_old_failures_are_forgotten(self):
        throttle, clock = self.make(free_failures=3, base_delay=10, forget_after=60)
        throttle.record_failure("k")
        throttle.record_failure("k")
        clock.now += 120
        throttle.record_failure("k")            # counter restarted: this is failure #1
        self.assertEqual(throttle.retry_after("k"), 0)

    def test_memory_is_bounded(self):
        throttle, _ = self.make(max_keys=100)
        for index in range(500):
            throttle.record_failure("k%d" % index)
        self.assertLessEqual(len(throttle._state), 100)


if __name__ == "__main__":
    unittest.main()
