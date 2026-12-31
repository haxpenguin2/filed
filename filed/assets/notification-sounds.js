(function () {
    var form = document.getElementById("account-notification-sounds-form");
    if (!form) return;
    var filter = document.getElementById("notification-sound-filter");
    var selects = form.querySelectorAll("select");
    var allOptions = [];
    var current = null;
    var stopTimer = null;
    var i;

    // Remember every option so the filter can rebuild each list without losing the saved choice.
    for (i = 0; i < selects.length; i++) {
        (function (select) {
            var options = [];
            for (var j = 0; j < select.options.length; j++) {
                options.push({value: select.options[j].value, text: select.options[j].text,
                              url: select.options[j].getAttribute("data-url") || "",
                              fixed: !select.options[j].getAttribute("data-url")});
            }
            allOptions.push({select: select, options: options});
        }(selects[i]));
    }

    function applyFilter() {
        var needle = String(filter && filter.value || "").toLowerCase();
        for (var k = 0; k < allOptions.length; k++) {
            var entry = allOptions[k], select = entry.select, chosen = select.value;
            while (select.options.length) select.remove(0);
            for (var m = 0; m < entry.options.length; m++) {
                var item = entry.options[m];
                if (!item.fixed && needle && item.text.toLowerCase().indexOf(needle) < 0 && item.value !== chosen) continue;
                var option = document.createElement("option");
                option.value = item.value; option.text = item.text;
                if (item.url) option.setAttribute("data-url", item.url);
                if (item.value === chosen) option.selected = true;
                select.add(option);
            }
        }
    }
    if (filter) filter.addEventListener("input", applyFilter, false);

    function stopPreview() {
        if (stopTimer) { window.clearTimeout(stopTimer); stopTimer = null; }
        if (current) { try { current.pause(); } catch (ignorePause) {} current = null; }
    }

    form.addEventListener("click", function (event) {
        var button = event.target;
        while (button && button !== form && !(button.classList && button.classList.contains("notification-sound-preview"))) button = button.parentNode;
        if (!button || button === form) return;
        var select = document.getElementById(button.getAttribute("data-target"));
        if (!select) return;
        var option = select.options[select.selectedIndex];
        var url = (option && option.getAttribute("data-url")) || select.getAttribute("data-default-url") || "";
        stopPreview();
        if (!url || typeof window.Audio !== "function") return;
        try {
            current = new Audio(url);
            current.volume = 0.6;
            var result = current.play();
            if (result && result.catch) result.catch(function () {});
            stopTimer = window.setTimeout(stopPreview, 6000);
        } catch (ignorePlay) {}
    }, false);
}());
