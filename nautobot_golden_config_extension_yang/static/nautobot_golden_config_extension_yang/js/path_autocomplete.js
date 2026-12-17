// Path suggestions for the "Create YANG Rule" form: queries the path search view as the user types and fills
// the field's datalist, labelling each path with its model family and verification status (MH-4, MH-6).
(function () {
    "use strict";
    const script = document.currentScript;
    const searchUrl = script.dataset.searchUrl;
    const pathInput = document.getElementById("id_path");
    const platformSelect = document.getElementById("id_platform");
    const datalist = document.getElementById("yang-path-suggestions");
    const status = document.getElementById("yang-path-status");
    if (!pathInput || !platformSelect || !datalist) {
        return;
    }
    let timer = null;
    let latest = [];

    function describe(result) {
        return `${result.family === "openconfig" ? "OpenConfig" : "Native"} · ${result.status}` +
            (result.source === "reviewed" ? " · reviewed mapping" : "");
    }

    function showStatus() {
        const chosen = latest.find((result) => result.path === pathInput.value);
        status.textContent = chosen ? describe(chosen) : "";
    }

    async function search() {
        const platform = platformSelect.value;
        const text = pathInput.value.trim();
        if (!platform || text.length < 2) {
            return;
        }
        const url = `${searchUrl}?platform=${encodeURIComponent(platform)}&q=${encodeURIComponent(text)}`;
        const response = await fetch(url, {headers: {Accept: "application/json"}, credentials: "same-origin"});
        if (!response.ok) {
            return;
        }
        latest = (await response.json()).results;
        datalist.replaceChildren(...latest.map((result) => {
            const option = document.createElement("option");
            option.value = result.path;
            option.label = describe(result);
            return option;
        }));
        showStatus();
    }

    pathInput.addEventListener("input", () => {
        clearTimeout(timer);
        timer = setTimeout(search, 250);
        showStatus();
    });
})();
