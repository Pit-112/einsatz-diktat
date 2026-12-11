// Anleitung Kurzbefehl: Adresse dieses Servers eintragen, Schlüssel direkt hier erzeugen und kopieren.
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var url = location.origin + "/api/kurzbefehl";
  $("url").textContent = url;

  var toastTimer;
  function toast(t) {
    var el = $("toast"); el.textContent = t; el.classList.add("zeigen");
    clearTimeout(toastTimer); toastTimer = setTimeout(function () { el.classList.remove("zeigen"); }, 2400);
  }
  function kopieren(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) return navigator.clipboard.writeText(text);
    return new Promise(function (ok, fehler) {
      var t = document.createElement("textarea"); t.value = text; document.body.appendChild(t); t.select();
      try { document.execCommand("copy") ? ok() : fehler(); } catch (e) { fehler(e); }
      document.body.removeChild(t);
    });
  }
  $("urlKopieren").onclick = function () {
    kopieren(url).then(function () { toast("Adresse kopiert"); }, function () { toast("Bitte Adresse abschreiben"); });
  };

  fetch("/api/ich", { credentials: "same-origin" }).then(function (r) {
    if (r.status === 401) { $("anmeldeHinweis").classList.remove("versteckt"); $("schluesselErzeugen").disabled = true; }
  }, function () {});

  var wert = null;
  $("schluesselErzeugen").onclick = function () {
    var k = $("schluesselErzeugen"); k.disabled = true;
    fetch("/api/schluessel", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: "Apple Watch" }) })
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.detail || ("Fehler " + r.status)); return j; }); })
      .then(function (j) {
        wert = "Bearer " + j.schluessel;
        $("schluesselText").textContent = wert;
        $("schluesselAnzeige").classList.remove("versteckt");
        k.textContent = "Schlüssel erzeugt"; k.classList.remove("primaer");
        toast("Jetzt „Schlüssel kopieren“ tippen");
      })
      .catch(function (e) { k.disabled = false; toast(e.message); });
  };
  $("schluesselNochmal").onclick = function () {
    if (wert) kopieren(wert).then(function () { toast("Schlüssel kopiert"); }, function () { toast("Kopieren nicht möglich"); });
  };
})();
