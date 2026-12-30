const DEFAULTS = { micEnabled: true, lang: "auto", rate: 1.3 };

const $ = (id) => document.getElementById(id);
const micToggle = $("micToggle");
const langSel = $("lang");
const rateSel = $("rate");
const savedEl = $("saved");

chrome.storage.sync.get(DEFAULTS, (cfg) => {
  micToggle.classList.toggle("on", cfg.micEnabled);
  langSel.value = cfg.lang;
  rateSel.value = String(cfg.rate);
});

let saveTimer = null;
function save(patch) {
  chrome.storage.sync.set(patch, () => {
    savedEl.classList.add("show");
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => savedEl.classList.remove("show"), 1200);
  });
}

micToggle.addEventListener("click", () => {
  const on = !micToggle.classList.contains("on");
  micToggle.classList.toggle("on", on);
  save({ micEnabled: on });
});

langSel.addEventListener("change", () => save({ lang: langSel.value }));
rateSel.addEventListener("change", () => save({ rate: parseFloat(rateSel.value) }));
