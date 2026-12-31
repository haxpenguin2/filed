"""In-memory rooms for the draw-and-guess game ("draw": true in game.json). Rooms vanish on restart."""
import difflib, random, threading, time

WORDS = ("apple banana bicycle bridge butterfly cactus camera candle castle cat cloud crown dog dragon drum elephant "
         "envelope fish flower frog ghost guitar hammer hat house igloo island jellyfish key kite ladder lamp lion "
         "moon mountain mushroom octopus owl pencil penguin pizza rainbow robot rocket scissors shark snail snowman "
         "spider star sun tent train tree turtle umbrella volcano whale window keyboard mouse laptop router server battery magnet telescope microscope atom planet "
         "satellite dice wizard sword potion headphones joystick floppy printer calculator alien").split()
WEIRD = ["tax collector", "birthday cake", "treasure map", "lifeguard", "astronaut", "rainy day", "camping trip",
         "sleepy cat", "snowball fight", "pirate ship", "ice cream truck", "traffic jam"]
# Other answers that count. Keys are prompts, values are comma-separated.
ALIASES = {k: v.split(",") for k, v in {
    "tax collector": "irs agent,irs,taxman,tax man", "bicycle": "bike", "laptop": "notebook computer", "cat": "kitty,kitten",
    "dog": "puppy,doggo", "rocket": "spaceship,rocket ship", "ghost": "spirit,phantom", "house": "home", "plane": "airplane",
    "wizard": "mage,sorcerer", "satellite": "sputnik", "joystick": "controller", "robot": "bot", "planet": "world",
    "wizard doing taxes": "mage doing taxes,sorcerer doing taxes", "frog on a video call": "frog on zoom,zoom frog",
    "ghost using wifi": "ghost on wifi,ghost using internet", "potato astronaut": "space potato",
    "pizza in love": "romantic pizza", "cactus giving hugs": "hugging cactus", "sad volcano": "crying volcano"}.items()}


def plain(text):
    words = "".join(c if c.isalnum() else " " for c in text.lower()).split()
    return " ".join(w for w in words if w not in ("a", "an", "the"))


def typos(a, b):
    """Edit distance where swapping two neighbouring letters counts as one."""
    rows = [list(range(len(b) + 1))]
    for i in range(1, len(a) + 1):
        row = [i]
        for j in range(1, len(b) + 1):
            best = min(rows[i - 1][j] + 1, row[j - 1] + 1, rows[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                best = min(best, rows[i - 2][j - 2] + 1)
            row.append(best)
        rows.append(row)
    return rows[-1][-1]


def matches(guess, word):
    guess = plain(guess)
    answers = [plain(a) for a in [word] + ALIASES.get(word, [])]
    if guess in answers or guess.rstrip("s") in answers or guess.replace(" ", "") in [a.replace(" ", "") for a in answers]:
        return True
    if guess in WORDS or guess in "plane plant horse mouse house castle candle cattle water tree three star stair".split():  # real words are not typos
        return False
    return any(len(a) >= 5 and guess[:1] == a[:1] and typos(guess, a) <= (2 if len(a) >= 10 else 1) for a in answers)


WORDS = sorted(set(WORDS + """ant axe bacon badge bag ball balloon bamboo banjo barn basket bat bathtub beach beard bed bee bell belt bench bird blanket boat bone book boot bottle bowl box brain branch bread brick broom brush bubble bucket burger bus cabin cage cake camel camp can canoe cap car card carrot cart cave chain chair chalk cheese cherry chess chicken chimney church circus clock clown coat coconut coffee coin comb compass computer cookie corn cow crab crane crayon cube cup cupcake curtain cushion deer desert desk diamond dinosaur doctor doll dolphin donkey donut door dress drill duck eagle ear earth egg engine eye fan farm feather fence fire firework flag flame flashlight flute fly fork fort fountain fox fridge garden gate gem gift giraffe glasses globe glove glue goat grapes grass guitarist hamster hand hanger harp heart hedgehog helicopter helmet hippo honey hook horn horse hospital hotdog hourglass ice icicle iron jacket jar jeep jet judge juice jungle kangaroo kettle king kitchen knee knife knight koala ladybug lake lantern leaf lemon leopard library lighthouse lightning lime lip lizard llama lobster lock log lollipop magician mailbox map mask match mattress maze medal melon mermaid meteor microphone milk mirror mitten monkey monster mop mosquito motorcycle mouth muffin mug museum nail necklace needle nest net newspaper ninja nose notebook nurse nut oar ocean onion orange orchestra ostrich oven paddle paint palace pan pancake panda pants paper parachute park parrot peach peacock peanut pear pearl peas pen pepper piano pickle pie pig pillow pilot pineapple pipe pirate plate plug plum pocket polarbear pond popcorn porcupine potato present pretzel prince princess prison pumpkin puppet puzzle pyramid queen quilt rabbit raccoon radio raft rain raincoat rake rat razor refrigerator reindeer rhino ribbon rice ring river road rock roof rope rose ruler sack saddle sail salad salt sandal sandwich saw saxophone scarf school scooter scorpion seahorse seal seashell seesaw shadow shampoo sheep shelf shell shield ship shirt shoe shovel shower shrimp sink skateboard skeleton ski skirt skull skunk sled slide slipper sloth smoke snake sneaker soap sock sofa spaceship spade spaghetti sparrow spatula sponge spoon square squid squirrel stadium stairs stamp stapler starfish statue steak stethoscope stool stopwatch stove strawberry submarine suitcase sunflower surfboard sushi swan sweater swing sword table tablet taco tail tambourine tank tape target taxi teacher teapot teeth telephone television tennis thermometer thimble throne thumb ticket tiger tire toast toaster toe toilet tomato tongue toolbox tooth toothbrush torch tornado tortoise towel tower tractor trampoline trap trash tray treasure triangle tricycle trolley trombone trophy truck trumpet tuba tulip tunnel turkey tv tweezers ukulele unicorn unicycle vacuum vampire van vase vest violin vulture waffle wagon wallet walnut walrus wand wardrobe wasp watch waterfall watermelon wave web wedding well wheel wheelbarrow whip whisk whistle wig windmill wing witch wolf wood worm wrench wrist xylophone yacht yarn yoyo zebra zipper zombie zoo""".split()))
TURN, IDLE, MAX_PLAYERS = 80, 15, 12


class DrawRooms:
    def __init__(self, names, clock=time.time):
        self.names, self.clock, self.rooms, self.lock = names, clock, {}, threading.Lock()

    @staticmethod
    def pick(used):
        """A prompt this room has not had yet; a list starts over once it runs out."""
        pool = WEIRD if random.random() < 0.15 and not used.issuperset(WEIRD) else WORDS
        fresh = [w for w in pool if w not in used]
        if not fresh:
            used.difference_update(pool)
            fresh = pool
        word = random.choice(fresh)
        used.add(word)
        return word

    def api(self, uid, action, query, body):
        data = body if isinstance(body, dict) else query
        code = str(data.get("room") or "lobby").lower()[:12]
        with self.lock:
            now = self.clock()
            for key, old in list(self.rooms.items()):
                old["seen"] = {u: t for u, t in old["seen"].items() if now - t < IDLE}
                if not old["seen"]:
                    del self.rooms[key]
            if code not in self.rooms and len(self.rooms) >= 50:
                return 429, {"ok": False, "error": "Too many rooms"}
            room = self.rooms.setdefault(code, {"seen": {}, "scores": {}, "drawer": None, "word": "", "end": 0,
                                                "lines": [], "chat": [], "got": set(), "turn": 0, "wipe": 0, "order": [], "used": set()})
            if uid not in room["seen"] and len(room["seen"]) >= MAX_PLAYERS:
                return 409, {"ok": False, "error": "Room is full"}
            room["seen"][uid] = now
            room["scores"].setdefault(uid, 0)
            name = self.names([uid]).get(uid, "Player")
            drawing = room["drawer"] == uid
            if room["word"]:
                guessers = set(room["seen"]) - {room["drawer"]}
                if now >= room["end"] or room["drawer"] not in room["seen"] or guessers <= room["got"]:
                    room["last"] = {"word": room["word"], "got": list(self.names(list(room["got"])).values())}
                    room["chat"].append("Round %d over. The word was %s." % (room["turn"], room["word"]))
                    room["word"] = ""
            if action == "start" and not room["word"] and len(room["seen"]) > 1:
                order = list(room["seen"])
                last = room["drawer"]
                room["drawer"] = order[(order.index(last) + 1) % len(order)] if last in order else uid
                room.update(word=self.pick(room["used"]), end=now + TURN, lines=[], got=set(), turn=room["turn"] + 1,
                            order=[])
                room["chat"].append("Round %d started." % room["turn"])
                room["order"] = random.sample([i for i, c in enumerate(room["word"]) if c != " "], len(room["word"].replace(" ", "")))
            elif action == "clear" and drawing and room["word"]:
                room["lines"], room["wipe"] = [], room["wipe"] + 1
            elif action == "undo" and drawing and room["word"] and room["lines"]:
                stroke = room["lines"][-1][6]
                room["lines"] = [l for l in room["lines"] if l[6] != stroke]
                room["wipe"] += 1
            elif action == "draw" and drawing and room["word"]:
                for line in (data.get("lines") or [])[:200]:
                    if (isinstance(line, list) and len(line) == 7 and len(room["lines"]) < 6000
                            and all(type(n) is int and n >= 0 for n in line) and max(line[:4]) <= 800
                            and line[4] <= 0xFFFFFF and 1 <= line[5] <= 60):
                        room["lines"].append(line)
            close = False
            if action == "guess":
                text = str(data.get("text") or "").strip()[:60]
                if text and room["word"] and (drawing or uid in room["got"]):
                    pass  # people who know the word stay quiet until the turn ends
                elif text and room["word"] and matches(text, room["word"]):
                    room["got"].add(uid)
                    room["scores"][uid] += 10 + int(room["end"] - now) // 8
                    room["scores"][room["drawer"]] = room["scores"].get(room["drawer"], 0) + 5
                    room["chat"].append("%s guessed it!" % name)
                elif text:
                    close = bool(room["word"]) and difflib.SequenceMatcher(None, text.lower(), room["word"]).ratio() >= 0.75
                    room["chat"].append("%s: %s" % (name, text))
                del room["chat"][:-30]
            names = self.names(list(room["seen"]))
            try:
                since = max(0, int(data.get("since") or 0))
            except (TypeError, ValueError):
                since = 0
            word = room["word"]
            left = max(0, int(room["end"] - now)) if word else 0
            hints = 0 if left > TURN // 2 else 1 if left > TURN // 4 else 2
            shown = set(room["order"][:min(hints, max(0, len(word) - 2))])
            masked = "".join(c if c == " " or i in shown else "_" for i, c in enumerate(word))
            return 200, {
                "ok": True, "turn": "%d.%d" % (room["turn"], room["wipe"]), "close": close, "round": room["turn"], "last": room.get("last"), "active": bool(word), "you": room["drawer"] == uid,
                "drawer": names.get(room["drawer"], ""), "left": left, "total": TURN,
                "word": word if room["drawer"] == uid or uid in room["got"] else masked,
                "players": sorted(([names.get(u, "Player"), room["scores"][u], u in room["got"], u == room["drawer"]] for u in room["seen"]),
                                  key=lambda p: -p[1]),
                "chat": room["chat"], "lines": room["lines"][since:]}
