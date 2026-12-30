// The static page: the interface of the local version (cdlc/web/static) with the browser doing the work.
import * as backend from "./backend.mjs";
import * as folder from "./folder.mjs";

const $ = selector => document.querySelector(selector);
const element = (tag, properties, ...children) => {
  const e = Object.assign(document.createElement(tag), properties);
  e.append(...children);
  return e;
};

window.cdlcBackend = backend;
backend.loading.onchange = file => { $("#chosen-tab").textContent = `${file.name} — loading the tools (a download the first time)…`; };
window.onbeforeunload = event => { if (backend.busy()) event.preventDefault(); };

// What is different here
$("#view-new .page-head p").append(" Everything runs in this browser: your files never leave your computer.");
$("#view-songs .page-head p").textContent = "What you have generated in this browser. Download what you want to keep: clearing the site's data deletes it.";
$("#view-settings .page-head p").textContent = "Game folder, browser and tone library.";
$("#checks").previousElementSibling.querySelector("h2").textContent = "This browser";
$("#tone-banner-msg").textContent = "Choose the game's dlc folder to reuse the tones of your CDLC. The browser may call it “upload”, but nothing is sent. Otherwise a generic tone is used.";
$("#btn-tones").textContent = "Extract tones from your CDLC";

const gameCard = $("#cfg-dlc").closest(".card"), gameText = gameCard.querySelector("p"), message = $("#cfg-msg");
gameCard.querySelector(".inline-form").style.display = "none";       // app.js still writes in its field
if (folder.supported) {
  const choose = element("button", { className: "btn primary" }, "Choose folder"), forget = element("button", { className: "btn" }, "Forget it");
  const show = () => {
    gameText.textContent = folder.name() ? `The songs are copied to the folder “${folder.name()}”, and the previous version is deleted.`
      : "Choose the Rocksmith 2014 dlc folder to copy the songs there. On Windows, browsers do not let a page use Program Files, "
        + "where Steam usually is: in that case, download each song and move it to the folder yourself.";
    forget.hidden = !folder.name();
  };
  const refresh = () => { show(); window.loadSettings(); window.updateDeployHint(); };
  choose.onclick = async () => {
    message.textContent = "";
    try { await folder.choose(); refresh(); }
    catch (e) { if (e.name !== "AbortError") { message.className = "small err"; message.textContent = e.message; } }
  };
  forget.onclick = async () => { await folder.forget(); refresh(); };
  gameCard.append(element("div", { className: "inline-form" }, choose, forget));
  show();
} else {
  gameText.textContent = "This browser does not let a page write in a folder (Chrome and Edge do). Download each song into the Rocksmith 2014 dlc folder: "
    + "if the browser asks where to save it, choose that folder; otherwise move it there.";
  $("#m-deploy").checked = false;
  $("#m-deploy").closest(".switch").style.display = "none";          // .switch has a display: hidden does nothing
}

const link = (href, text) => element("a", { href, target: "_blank" }, text);      // another tab: a song may be on its way here
$("main").append(element("footer", { className: "muted small" }, link("https://github.com/kamus1/rocksmith-auto-cdlc", "Source code"),
  " · ", link("./licenses.html", "Licenses"), " · Use audio you own. Not affiliated with Ubisoft."));
$("main > footer").style.marginTop = "32px";
$("main > footer").querySelectorAll("a").forEach(a => { a.style.color = "inherit"; });

// A plain script, as in the local version: its functions are global
document.body.append(element("script", { src: "./app.js" }));
