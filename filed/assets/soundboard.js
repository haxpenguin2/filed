(function () {
    function copyText(value) {
        if (navigator.clipboard && navigator.clipboard.writeText) return navigator.clipboard.writeText(value);
        var field = document.createElement("textarea");
        field.value = value; field.style.position = "fixed"; field.style.left = "-9999px";
        document.body.appendChild(field); field.select();
        try { document.execCommand("copy"); } finally { document.body.removeChild(field); }
        return Promise.resolve();
    }
    document.addEventListener("click", function (event) {
        var button = event.target;
        while (button && button !== document && !(button.classList && button.classList.contains("soundboard-copy"))) button = button.parentNode;
        if (!button || button === document) return;
        var value = button.getAttribute("data-embed") || "";
        copyText(value).then(function () {
            button.textContent = "Copied";
            window.setTimeout(function () { button.textContent = "Copy chat embed"; }, 1400);
        }, function () { button.textContent = "Copy failed"; });
    }, false);
}());
