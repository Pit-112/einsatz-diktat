// Einsatz-Diktat – Server-Version. Aufnahme im Browser, Umwandlung auf dem eigenen Server.
(function () {
  "use strict";

  var VERSION = "S1";
  var ABSCHNITTE = ["Allgemein", "Alarmierung", "Lage", "Maßnahmen", "Stoffe/Messungen", "Personen", "Schäden/Umwelt", "Übergabe"];
  var ZULETZT_KEY = "einsatzDiktat.server.zuletzt";

  var liste = [];          // Einsätze (Übersicht)
  var offen = null;        // geöffneter Einsatz inkl. bausteine
  var ausstehend = [];     // noch nicht hochgeladene Aufnahmen/Texte (IndexedDB)
  var angemeldet = false;

  var $ = function (id) { return document.getElementById(id); };
  function zwei(n) { return (n < 10 ? "0" : "") + n; }
  function uhrzeit(d) { return zwei(d.getHours()) + ":" + zwei(d.getMinutes()); }
  function datum(d) { return zwei(d.getDate()) + "." + zwei(d.getMonth() + 1) + "." + d.getFullYear(); }
  function zuletzt() { try { return Number(localStorage.getItem(ZULETZT_KEY)) || null; } catch (e) { return null; } }
  function setzeZuletzt(id) { try { localStorage.setItem(ZULETZT_KEY, String(id)); } catch (e) {} }
  $("version").textContent = VERSION;

  var toastTimer;
  function toast(t) {
    var el = $("toast"); el.textContent = t; el.classList.add("zeigen");
    clearTimeout(toastTimer); toastTimer = setTimeout(function () { el.classList.remove("zeigen"); }, 2400);
  }

  /* ---------- Server-Zugriff ---------- */
  function ApiFehler(status, meldung) { this.status = status; this.message = meldung; }
  function api(methode, pfad, daten) {
    var opt = { method: methode, credentials: "same-origin", headers: {} };
    if (daten instanceof FormData) opt.body = daten;
    else if (daten !== undefined) { opt.body = JSON.stringify(daten); opt.headers["Content-Type"] = "application/json"; }
    return fetch(pfad, opt).then(function (r) {
      if (r.status === 401 && pfad !== "/api/anmelden") { zeigeLogin(); }
      return r.json().catch(function () { return {}; }).then(function (j) {
        if (!r.ok) throw new ApiFehler(r.status, (j && j.detail) || ("Fehler " + r.status));
        return j;
      });
    }, function () { throw new ApiFehler(0, "Server nicht erreichbar"); });
  }
  function istNetzfehler(err) { return !err || err.status === 0 || err.status >= 500 || err.status === 429 || err.status === 401; }

  /* ---------- Ansichten ---------- */
  function zeige(name) {
    ["login", "liste", "einsatz"].forEach(function (n) { $("ansicht-" + n).classList.toggle("versteckt", n !== name); });
    window.scrollTo(0, 0);
  }
  function zeigeLogin() {
    angemeldet = false; stoppeEreignisse();
    zeige("login"); $("loginPasswort").value = "";
  }
  function zeigeListe() {
    offen = null; zeige("liste");
    ladeListe(); ladeStatus();
  }
  function oeffneEinsatz(id) {
    setzeZuletzt(id);
    return api("GET", "/api/einsaetze/" + id).then(function (e) {
      offen = e; zeige("einsatz");
      $("live").textContent = ""; $("eingabe").value = "";
      zeichneAbschnitte(); zeichneVerlauf();
      try { history.pushState({ einsatz: id }, "", "#einsatz"); } catch (err) {}
    }, function (err) { toast(err.message); });
  }
  window.addEventListener("popstate", function () {
    if (!$("ansicht-einsatz").classList.contains("versteckt")) zeigeListe();
  });

  /* ---------- Anmeldung ---------- */
  $("loginForm").onsubmit = function (ev) {
    ev.preventDefault();
    $("loginFehler").textContent = ""; $("loginKnopf").disabled = true;
    api("POST", "/api/anmelden", { name: $("loginName").value.trim(), passwort: $("loginPasswort").value })
      .then(function () { $("loginPasswort").value = ""; nachAnmeldung(); },
            function (err) { $("loginFehler").textContent = err.message; })
      .then(function () { $("loginKnopf").disabled = false; });
  };
  $("abmelden").onclick = function () {
    api("POST", "/api/abmelden").catch(function () {}).then(zeigeLogin);
  };
  function nachAnmeldung() {
    angemeldet = true;
    starteEreignisse();
    zeigeListe();
    uebernahmeAusUrl();
    ausstehendeSenden();
  }

  /* ---------- Übersicht ---------- */
  function ladeListe() {
    return api("GET", "/api/einsaetze").then(function (l) { liste = l; zeichneEinsatzListe(); },
      function (err) { if (err.status !== 401) $("einsatzListe").innerHTML = '<div class="leerhinweis">Server nicht erreichbar.</div>'; });
  }
  function zeichneEinsatzListe() {
    var box = $("einsatzListe"); box.innerHTML = "";
    $("einsatzAnzahl").textContent = liste.length ? "(" + liste.length + ")" : "";
    zeichneAusstehendHinweis();
    if (!liste.length) { box.innerHTML = '<div class="leerhinweis">Noch keine Einsätze. Mit „+ Neuer Einsatz“ beginnen.</div>'; return; }
    var zl = zuletzt();
    liste.forEach(function (e) {
      var b = document.createElement("button"); b.type = "button";
      b.className = "einsatz" + (e.id === zl ? " aktuell" : "");
      var t = document.createElement("div"); t.className = "e-titel"; t.textContent = e.titel;
      var m = document.createElement("div"); m.className = "e-meta";
      var n = e.anzahl + ausstehend.filter(function (a) { return a.einsatzId === e.id; }).length;
      m.textContent = datum(new Date(e.start)) + " · " + n + (n === 1 ? " Baustein" : " Bausteine") + (e.id === zl ? " · zuletzt geöffnet" : "");
      var l = document.createElement("div"); l.className = "e-letzt"; l.textContent = e.letzter_text || "–";
      b.appendChild(t); b.appendChild(m); b.appendChild(l);
      b.onclick = function () { oeffneEinsatz(e.id); };
      box.appendChild(b);
    });
  }
  function zeichneAusstehendHinweis() {
    var n = ausstehend.length, el = $("ausstehendHinweis");
    el.classList.toggle("versteckt", !n);
    el.textContent = n ? n + (n === 1 ? " Aufnahme wartet" : " Aufnahmen warten") + " auf Verbindung zum Server und werden automatisch hochgeladen." : "";
  }
  function ladeStatus() {
    api("GET", "/api/status").then(function (s) {
      var name = String(s.modell || "").split("/").pop();
      $("serverstatus").textContent = "Server verbunden · Modell " + name + (s.modell_geladen ? " (geladen)" : " (wird beim nächsten Diktat geladen, erstes Diktat dauert länger)") +
        " · Warteschlange " + s.warteschlange + " · " + s.cpu_threads + " Threads · Server " + s.version;
    }, function (err) { if (err.status !== 401) $("serverstatus").textContent = "Server nicht erreichbar – Aufnahmen werden auf dem Gerät gemerkt."; });
  }
  $("reset").onclick = function () { location.replace(location.pathname); };

  /* ---------- Einsatz ---------- */
  function zeichneEinsatzKopf() {
    if (!offen) return;
    $("einsatzTitel").textContent = offen.titel;
    var n = offen.bausteine.length + ausstehendFuer(offen.id).length;
    $("einsatzSub").textContent = "begonnen " + datum(new Date(offen.start)) + " " + uhrzeit(new Date(offen.start)) + " · " + n + (n === 1 ? " Baustein" : " Bausteine");
  }
  function zeichneAbschnitte() {
    if (!offen) return;
    var box = $("abschnitte"); box.innerHTML = "";
    ABSCHNITTE.forEach(function (a) {
      var b = document.createElement("button");
      b.type = "button"; b.className = "chip" + (a === offen.abschnitt ? " aktiv" : ""); b.textContent = a;
      b.onclick = function () {
        offen.abschnitt = a; zeichneAbschnitte();
        api("PATCH", "/api/einsaetze/" + offen.id, { abschnitt: a }).catch(function () {});
      };
      box.appendChild(b);
    });
  }
  function ausstehendFuer(eid) { return ausstehend.filter(function (a) { return a.einsatzId === eid; }); }

  var neuesteId = null;
  var ZUSTAND = { wartet: "wartet auf Umwandlung", laeuft: "wird umgewandelt …", hochgeladen: "hochgeladen" };

  function zeichneVerlauf() {
    if (!offen) return;
    var box = $("verlauf"); box.innerHTML = "";
    zeichneEinsatzKopf();
    // Einträge: Server-Bausteine und lokal ausstehende, nach Zeit sortiert, neueste oben
    var eintraege = offen.bausteine.map(function (b) { return { server: b, zeit: b.zeit }; })
      .concat(ausstehendFuer(offen.id).map(function (a) { return { lokal: a, zeit: a.zeit }; }));
    eintraege.sort(function (x, y) { return new Date(y.zeit) - new Date(x.zeit) || ((y.server && y.server.id) || 0) - ((x.server && x.server.id) || 0); });
    $("anzahl").textContent = eintraege.length ? "(" + eintraege.length + ")" : "";
    if (!eintraege.length) { box.innerHTML = '<div class="leerhinweis">Noch keine Bausteine. Abschnitt wählen und „Diktieren“ tippen.</div>'; return; }
    eintraege.forEach(function (x) { box.appendChild(x.server ? serverBaustein(x.server) : lokalerBaustein(x.lokal)); });
    neuesteId = null;
  }

  function kopfZeile(zeit, abschnitt, zustand, zustandFehler) {
    var kopf = document.createElement("div"); kopf.className = "kopf";
    var links = document.createElement("span");
    links.appendChild(document.createTextNode(uhrzeit(new Date(zeit)) + " · "));
    var tag = document.createElement("span"); tag.className = "tag"; tag.textContent = abschnitt; links.appendChild(tag);
    if (zustand) {
      links.appendChild(document.createTextNode(" "));
      var z = document.createElement("span"); z.className = "zustand" + (zustandFehler ? " fehler" : ""); z.textContent = zustand;
      links.appendChild(z);
    }
    var rechts = document.createElement("span");
    kopf.appendChild(links); kopf.appendChild(rechts);
    return { kopf: kopf, rechts: rechts };
  }
  function miniKnopf(text, fn) {
    var b = document.createElement("button"); b.className = "mini"; b.type = "button"; b.textContent = text; b.onclick = fn; return b;
  }
  function loeschKnopf(fn) {
    var bereit = false, k = miniKnopf("Löschen", function () {
      if (!bereit) { bereit = true; k.textContent = "Wirklich?"; setTimeout(function () { bereit = false; k.textContent = "Löschen"; }, 3000); return; }
      fn();
    });
    return k;
  }

  function serverBaustein(b) {
    var el = document.createElement("div");
    var inArbeit = b.status === "wartet" || b.status === "laeuft" || b.status === "hochgeladen";
    var fehler = b.status === "fehler";
    el.className = "nachricht" + (inArbeit ? " laeuft" : "") + (fehler ? " leer" : "") + (b.id === neuesteId ? " neu" : "");
    var k = kopfZeile(b.zeit, b.abschnitt, inArbeit ? ZUSTAND[b.status] : (fehler ? "Fehler" : ""), fehler);
    var inhalt = document.createElement("div"); inhalt.className = "inhalt";
    if (inArbeit) inhalt.textContent = b.status === "laeuft" ? "… wird umgewandelt" : "… wartet auf Umwandlung";
    else if (fehler) inhalt.textContent = "[" + (b.fehlertext === "Nichts erkannt" ? "Nichts erkannt – bitte neu diktieren oder löschen" : "Umwandlung fehlgeschlagen: " + (b.fehlertext || "unbekannt")) + "]";
    else inhalt.textContent = b.text;

    if (fehler && b.audio_vorhanden) k.rechts.appendChild(miniKnopf("Erneut umwandeln", function () {
      api("POST", "/api/bausteine/" + b.id + "/neu-umwandeln").then(ladeOffen, function (err) { toast(err.message); ladeOffen(); });
    }));
    if (!inArbeit) {
      var bearb = miniKnopf("Bearbeiten", function () {
        if (inhalt.isContentEditable) {
          var t = inhalt.innerText.trim();
          inhalt.contentEditable = "false"; bearb.textContent = "Bearbeiten";
          if (!t) { toast("Leerer Text – zum Entfernen „Löschen“ tippen"); zeichneVerlauf(); return; }
          api("PATCH", "/api/bausteine/" + b.id, { text: t }).then(function () { toast("Geändert"); ladeOffen(); },
            function (err) { toast(err.message); ladeOffen(); });
        } else {
          if (fehler) inhalt.textContent = "";
          inhalt.contentEditable = "true"; inhalt.focus(); bearb.textContent = "Fertig";
        }
      });
      k.rechts.appendChild(bearb);
    }
    k.rechts.appendChild(loeschKnopf(function () {
      api("DELETE", "/api/bausteine/" + b.id).then(ladeOffen, function (err) { toast(err.message); });
    }));
    el.appendChild(k.kopf); el.appendChild(inhalt);
    return el;
  }

  function lokalerBaustein(a) {
    var el = document.createElement("div");
    el.className = "nachricht laeuft" + (a.lid === neuesteId ? " neu" : "");
    var zustand = a.fehler ? "Fehler" : (a.sendet ? "wird hochgeladen" : "wartet auf Verbindung");
    var k = kopfZeile(a.zeit, a.abschnitt, zustand, !!a.fehler);
    var inhalt = document.createElement("div"); inhalt.className = "inhalt";
    inhalt.textContent = a.fehler ? "[" + a.fehler + "]" : (a.art === "text" ? a.text : (a.sendet ? "… wird hochgeladen" : "… Aufnahme gespeichert, wird hochgeladen, sobald der Server erreichbar ist"));
    k.rechts.appendChild(loeschKnopf(function () { ausstehendEntfernen(a.lid).then(zeichneVerlauf); }));
    el.appendChild(k.kopf); el.appendChild(inhalt);
    return el;
  }

  var ladeTimer = null;
  function ladeOffen() {
    if (!offen) return Promise.resolve();
    var id = offen.id;
    return api("GET", "/api/einsaetze/" + id).then(function (e) {
      if (offen && offen.id === id) {
        var alteIds = {}; offen.bausteine.forEach(function (b) { alteIds[b.id] = true; });
        var neu = e.bausteine.filter(function (b) { return !alteIds[b.id]; });
        if (neu.length) neuesteId = neu[neu.length - 1].id;
        var abschnitt = offen.abschnitt; offen = e; offen.abschnitt = abschnitt;
        zeichneVerlauf(); meldeFertigeTexte(e);
      }
    }, function (err) { if (err.status === 404) { toast("Einsatz wurde gelöscht"); zeigeListe(); } });
  }
  function ladeOffenBald() { clearTimeout(ladeTimer); ladeTimer = setTimeout(ladeOffen, 150); }

  var gemeldet = {};
  function meldeFertigeTexte(e) {
    e.bausteine.forEach(function (b) {
      if (gemeldet[b.id] === "warten" && (b.status === "fertig" || b.status === "fehler")) {
        if (b.status === "fertig") { $("live").textContent = "Erkannt: " + b.text; toast("Baustein umgewandelt"); }
        else toast(b.fehlertext === "Nichts erkannt" ? "Nichts erkannt" : "Umwandlung fehlgeschlagen");
        delete gemeldet[b.id]; aktualisiereStatuszeile();
      }
    });
  }
  function aktualisiereStatuszeile() {
    if (aktiv || !offen) return;
    var offenZahl = offen.bausteine.filter(function (b) { return b.status === "wartet" || b.status === "laeuft"; }).length;
    var lokal = ausstehendFuer(offen.id).length;
    if (lokal) setStatus(lokal + (lokal === 1 ? " Aufnahme wartet" : " Aufnahmen warten") + " aufs Hochladen …");
    else if (offenZahl) setStatus("Wird auf dem Server umgewandelt … (" + offenZahl + ")");
    else setStatus("Tippen zum Starten, nochmal tippen zum Beenden.");
  }

  /* ---------- Echtzeit-Aktualisierung (SSE, ersatzweise Abfrage alle 2 s) ---------- */
  var quelle = null, abfrageTimer = null;
  function starteEreignisse() {
    stoppeEreignisse();
    if (window.EventSource) {
      try {
        quelle = new EventSource("/api/ereignisse");
        quelle.onmessage = function (m) {
          var ev; try { ev = JSON.parse(m.data); } catch (e) { return; }
          if (offen && ev.einsatz_id === offen.id) ladeOffenBald();
          if (!offen) { ladeListeBald(); }
        };
        quelle.onopen = function () { if (offen) ladeOffenBald(); };
      } catch (e) { quelle = null; }
    }
    abfrageTimer = setInterval(function () {
      if (!angemeldet || document.hidden) return;
      var sseOk = quelle && quelle.readyState === 1;
      if (offen && !sseOk && offen.bausteine.some(function (b) { return b.status === "wartet" || b.status === "laeuft"; })) ladeOffen();
    }, 2000);
  }
  function stoppeEreignisse() {
    if (quelle) { quelle.close(); quelle = null; }
    if (abfrageTimer) { clearInterval(abfrageTimer); abfrageTimer = null; }
  }
  var listeTimer = null;
  function ladeListeBald() { clearTimeout(listeTimer); listeTimer = setTimeout(function () { if (!offen && angemeldet) ladeListe(); }, 300); }
  document.addEventListener("visibilitychange", function () {
    if (!document.hidden && angemeldet) {
      if (!quelle || quelle.readyState === 2) starteEreignisse();
      if (offen) ladeOffen(); else ladeListe();
      ausstehendeSenden();
    }
  });

  /* ---------- Offline-Zwischenspeicher (IndexedDB) ---------- */
  var dbVersprechen = null;
  function idb() {
    if (dbVersprechen) return dbVersprechen;
    dbVersprechen = new Promise(function (ok, fehler) {
      try {
        var r = indexedDB.open("einsatzDiktatServer", 1);
        r.onupgradeneeded = function () { r.result.createObjectStore("ausstehend", { keyPath: "lid" }); };
        r.onsuccess = function () { ok(r.result); };
        r.onerror = function () { fehler(r.error); };
      } catch (e) { fehler(e); }
    });
    return dbVersprechen;
  }
  function idbAlle() {
    return idb().then(function (d) { return new Promise(function (ok) {
      var r = d.transaction("ausstehend").objectStore("ausstehend").getAll();
      r.onsuccess = function () { ok(r.result || []); }; r.onerror = function () { ok([]); };
    }); }).catch(function () { return []; });
  }
  function idbPut(eintrag) {
    var kopie = Object.assign({}, eintrag); delete kopie.sendet; delete kopie.fehler;
    return idb().then(function (d) { return new Promise(function (ok) {
      var t = d.transaction("ausstehend", "readwrite"); t.objectStore("ausstehend").put(kopie);
      t.oncomplete = ok; t.onerror = ok;
    }); }).catch(function () {});
  }
  function ausstehendEntfernen(lid) {
    ausstehend = ausstehend.filter(function (a) { return a.lid !== lid; });
    zeichneAusstehendHinweis();
    return idb().then(function (d) { return new Promise(function (ok) {
      var t = d.transaction("ausstehend", "readwrite"); t.objectStore("ausstehend").delete(lid);
      t.oncomplete = ok; t.onerror = ok;
    }); }).catch(function () {});
  }
  function ausstehendHinzufuegen(eintrag) {
    eintrag.lid = Date.now() + "-" + Math.random().toString(36).slice(2);
    ausstehend.push(eintrag); neuesteId = eintrag.lid;
    return idbPut(eintrag).then(function () { return eintrag; });
  }

  var sendetGerade = false;
  function ausstehendeSenden() {
    if (sendetGerade || !angemeldet || !ausstehend.length) return Promise.resolve();
    sendetGerade = true;
    var liste_ = ausstehend.filter(function (a) { return !a.fehler; }).slice();
    var kette = Promise.resolve(), netzweg = false;
    liste_.forEach(function (a) {
      kette = kette.then(function () {
        if (netzweg) return;
        a.sendet = true; if (offen && offen.id === a.einsatzId) zeichneVerlauf();
        var anfrage;
        if (a.art === "text") anfrage = api("POST", "/api/bausteine", { einsatz_id: a.einsatzId, text: a.text, abschnitt: a.abschnitt, zeit: a.zeit });
        else {
          var fd = new FormData();
          fd.append("audio", a.blob, "aufnahme" + endung(a.blob.type));
          fd.append("abschnitt", a.abschnitt); fd.append("zeit", a.zeit);
          anfrage = api("POST", "/api/einsaetze/" + a.einsatzId + "/bausteine", fd);
        }
        return anfrage.then(function (b) {
          if (b && b.id) gemeldet[b.id] = "warten";
          neuesteId = b && b.id;
          return ausstehendEntfernen(a.lid).then(function () { if (offen && offen.id === a.einsatzId) return ladeOffen(); });
        }, function (err) {
          a.sendet = false;
          if (istNetzfehler(err)) netzweg = true;
          else a.fehler = "Hochladen abgelehnt: " + err.message;
          if (offen && offen.id === a.einsatzId) zeichneVerlauf();
        });
      });
    });
    return kette.then(function () {
      sendetGerade = false; zeichneAusstehendHinweis(); aktualisiereStatuszeile();
      if (!offen) ladeListeBald();
    });
  }
  function endung(typ) {
    typ = (typ || "").split(";")[0];
    return { "audio/mp4": ".m4a", "audio/x-m4a": ".m4a", "audio/webm": ".webm", "audio/wav": ".wav", "audio/mpeg": ".mp3" }[typ] || ".m4a";
  }
  window.addEventListener("online", function () { ausstehendeSenden(); });
  setInterval(function () { if (ausstehend.length && !document.hidden) ausstehendeSenden(); }, 20000);

  /* ---------- Aufnahme ---------- */
  var aktiv = false, rekorder = null, strom = null, teile = [], aufnahmeInfo = null;
  function setStatus(t) { $("status").textContent = t; }

  if (!navigator.mediaDevices || !window.MediaRecorder) {
    $("mic").disabled = true; $("mic").style.opacity = .4;
    setStatus("Aufnahme im Browser nicht möglich (nur über HTTPS) – bitte Tastatur-Mikrofon nutzen.");
  } else setStatus("Tippen zum Starten, nochmal tippen zum Beenden.");

  function starteAufnahme() {
    navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } })
      .then(function (s) {
        if (!aktiv) { s.getTracks().forEach(function (t) { t.stop(); }); return; }
        strom = s; teile = [];
        aufnahmeInfo = { einsatzId: offen ? offen.id : null, zeit: new Date().toISOString(), abschnitt: offen ? offen.abschnitt : "Allgemein" };
        rekorder = new MediaRecorder(s);
        rekorder.ondataavailable = function (ev) { if (ev.data && ev.data.size) teile.push(ev.data); };
        rekorder.onstop = verarbeiteAufnahme;
        rekorder.start(1000);
        setStatus("Aufnahme läuft – Abschnitt: " + aufnahmeInfo.abschnitt);
      })
      .catch(function (e) {
        aktiv = false; aktualisiereKnopf();
        setStatus("Kein Zugriff aufs Mikrofon: " + (e.name || e.message));
      });
  }
  function stoppeAufnahme() {
    aktiv = false; aktualisiereKnopf();
    if (rekorder && rekorder.state !== "inactive") { try { rekorder.stop(); } catch (e) {} }
    if (strom) { strom.getTracks().forEach(function (t) { t.stop(); }); strom = null; }
  }
  function verarbeiteAufnahme() {
    var typ = (rekorder && rekorder.mimeType) || "audio/mp4";
    var blob = new Blob(teile, { type: typ.split(";")[0] });
    rekorder = null; teile = [];
    if (!blob.size) { setStatus("Keine Aufnahme – bitte erneut versuchen."); return; }
    var info = aufnahmeInfo;
    if (!info || !info.einsatzId) { setStatus("Kein Einsatz geöffnet."); return; }
    setStatus("Wird hochgeladen …");
    ausstehendHinzufuegen({ art: "audio", einsatzId: info.einsatzId, abschnitt: info.abschnitt, zeit: info.zeit, blob: blob })
      .then(function () { zeichneVerlauf(); return ausstehendeSenden(); });
  }
  function aktualisiereKnopf() {
    $("mic").classList.toggle("laeuft", aktiv);
    $("mic").textContent = aktiv ? "Beenden" : "Diktieren";
  }
  $("mic").onclick = function () {
    if (aktiv) { stoppeAufnahme(); return; }
    if (!offen) return;
    aktiv = true; $("live").textContent = ""; aktualisiereKnopf();
    setStatus("Mikrofon wird geöffnet …");
    starteAufnahme();
  };

  /* ---------- Tastatur ---------- */
  $("hinzufuegen").onclick = function () {
    var t = $("eingabe").value.trim();
    if (!offen || !t) return;
    textBaustein(offen.id, t, offen.abschnitt).then(function () { $("eingabe").value = ""; toast("Baustein gespeichert"); });
  };
  function textBaustein(eid, text, abschnitt) {
    var zeit = new Date().toISOString();
    return api("POST", "/api/bausteine", { einsatz_id: eid, text: text, abschnitt: abschnitt, zeit: zeit })
      .then(function (b) { neuesteId = b.id; if (offen && offen.id === eid) return ladeOffen(); }, function (err) {
        if (!istNetzfehler(err)) { toast(err.message); throw err; }
        return ausstehendHinzufuegen({ art: "text", einsatzId: eid, abschnitt: abschnitt, zeit: zeit, text: text })
          .then(function () { zeichneVerlauf(); toast("Offline gespeichert – wird später hochgeladen"); });
      });
  }

  /* ---------- Export (gleiches Format wie die bisherige App) ---------- */
  function exportText(e, fuerCopilot) {
    var zeilen = [];
    if (fuerCopilot) zeilen.push("Erstelle den Einsatzbericht aus folgenden Diktat-Bausteinen (Uhrzeit = Zeitpunkt des Diktats, Abschnitt = Zuordnung beim Diktieren):", "");
    zeilen.push("EINSATZ-DIKTAT: " + e.titel);
    e.bausteine.forEach(function (b) {
      if (b.status !== "fertig" || !b.text) return;
      zeilen.push("[" + uhrzeit(new Date(b.zeit)) + "] [" + b.abschnitt + "] " + b.text);
    });
    return zeilen.join("\n");
  }
  function hatInhalt(e) { return e && e.bausteine.some(function (b) { return b.status === "fertig" && b.text; }); }
  function kopieren(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) return navigator.clipboard.writeText(text);
    return new Promise(function (ok, fehler) {
      var t = document.createElement("textarea"); t.value = text; document.body.appendChild(t); t.select();
      try { document.execCommand("copy") ? ok() : fehler(); } catch (err) { fehler(err); }
      document.body.removeChild(t);
    });
  }
  $("kopieren").onclick = function () {
    if (!hatInhalt(offen)) { toast("Keine Bausteine"); return; }
    kopieren(exportText(offen, true)).then(function () { toast("Kopiert – jetzt im Copilot-Agenten einfügen"); },
                                           function () { toast("Kopieren nicht möglich"); });
  };
  $("teilen").onclick = function () {
    if (!hatInhalt(offen)) { toast("Keine Bausteine"); return; }
    if (navigator.share) navigator.share({ title: offen.titel, text: exportText(offen, true) }).catch(function () {});
    else toast("Teilen wird hier nicht unterstützt");
  };
  function dateiname(e) {
    var d = new Date(e.start);
    return "Einsatz_" + d.getFullYear() + "-" + zwei(d.getMonth() + 1) + "-" + zwei(d.getDate()) + "_" + zwei(d.getHours()) + zwei(d.getMinutes()) + ".txt";
  }
  $("datei").onclick = function () {
    if (!hatInhalt(offen)) { toast("Keine Bausteine"); return; }
    var name = dateiname(offen);
    var blob = new Blob([exportText(offen, false)], { type: "text/plain" });
    var file; try { file = new File([blob], name, { type: "text/plain" }); } catch (err) {}
    if (file && navigator.canShare && navigator.canShare({ files: [file] })) {
      navigator.share({ files: [file], title: name }).catch(function () {});
    } else {
      var a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name;
      document.body.appendChild(a); a.click(); document.body.removeChild(a);
      setTimeout(function () { URL.revokeObjectURL(a.href); }, 2000);
    }
  };

  /* ---------- Einsatz verwalten ---------- */
  $("neuerEinsatz").onclick = function () {
    api("POST", "/api/einsaetze", { start: new Date().toISOString() })
      .then(function (e) { toast("Neuer Einsatz angelegt"); return oeffneEinsatz(e.id); },
            function (err) { toast(err.status === 0 ? "Server nicht erreichbar – Einsatz kann nicht angelegt werden" : err.message); });
  };
  $("zurueck").onclick = function () {
    if (location.hash === "#einsatz") { try { history.back(); return; } catch (err) {} }
    zeigeListe();
  };
  $("umbenennen").onclick = function () {
    if (!offen) return;
    var h = $("einsatzTitel"), e = offen;
    h.contentEditable = "true"; h.style.whiteSpace = "normal"; h.focus();
    try { document.execCommand("selectAll", false, null); } catch (err) {}
    toast("Titel tippen, dann außerhalb tippen");
    h.onblur = function () {
      h.contentEditable = "false"; h.style.whiteSpace = "";
      var t = h.textContent.trim();
      if (t && t !== e.titel) {
        api("PATCH", "/api/einsaetze/" + e.id, { titel: t }).then(function (r) { e.titel = r.titel; toast("Umbenannt"); },
          function (err) { toast(err.message); h.textContent = e.titel; });
      } else h.textContent = e.titel;
      h.onblur = null;
    };
    h.onkeydown = function (ev) { if (ev.key === "Enter") { ev.preventDefault(); h.blur(); } };
  };
  var loeschBereit = false;
  $("einsatzLoeschen").onclick = function () {
    if (!offen) return;
    if (!loeschBereit) {
      loeschBereit = true; $("einsatzLoeschen").textContent = "Wirklich ganzen Einsatz löschen?";
      setTimeout(function () { loeschBereit = false; $("einsatzLoeschen").textContent = "Einsatz löschen"; }, 3500); return;
    }
    loeschBereit = false; $("einsatzLoeschen").textContent = "Einsatz löschen";
    var id = offen.id;
    api("DELETE", "/api/einsaetze/" + id).then(function () {
      ausstehendFuer(id).forEach(function (a) { ausstehendEntfernen(a.lid); });
      toast("Einsatz gelöscht"); offen = null; $("zurueck").onclick();
    }, function (err) { toast(err.message); });
  };

  /* ---------- Übernahme aus Kurzbefehl (?text=...&abschnitt=...) ---------- */
  function abschnittErkennen(text) {
    var t = text.trim(), klein = t.toLowerCase().replace(/^abschnitt\s+/, "");
    for (var i = 0; i < ABSCHNITTE.length; i++) {
      var k = ABSCHNITTE[i].toLowerCase(), varianten = [k, k.split("/")[0]];
      for (var j = 0; j < varianten.length; j++) {
        if (klein.indexOf(varianten[j]) === 0) {
          var rest = klein.slice(varianten[j].length);
          if (rest === "" || /^[\s:,.\-]/.test(rest)) return { abschnitt: ABSCHNITTE[i], text: t.slice(t.length - rest.length).replace(/^[\s:,.\-]+/, "") };
        }
      }
    }
    return null;
  }
  var urlUebernahme = (function () {
    var q = new URLSearchParams(location.search);
    var text = q.get("text");
    if (!text) return null;
    try { history.replaceState(null, "", location.pathname); } catch (e) {}
    return { text: text, abschnitt: q.get("abschnitt"), t: q.get("t") };
  })();
  function uebernahmeAusUrl() {
    if (!urlUebernahme) return;
    var u = urlUebernahme; urlUebernahme = null;
    var kennung = u.text + "|" + (u.abschnitt || "") + "|" + (u.t || "");
    try { if (sessionStorage.getItem("einsatzDiktat.letzteUebernahme") === kennung) return; sessionStorage.setItem("einsatzDiktat.letzteUebernahme", kennung); } catch (e) {}
    var text = u.text, abschnitt = u.abschnitt, gefunden = abschnittErkennen(text);
    if (abschnitt && ABSCHNITTE.indexOf(abschnitt) >= 0) {}
    else if (gefunden) { abschnitt = gefunden.abschnitt; text = gefunden.text; }
    else abschnitt = "Allgemein";
    // Ziel: zuletzt geöffneter Einsatz, sonst ein neuer
    var zl = zuletzt();
    var ziel = zl ? api("GET", "/api/einsaetze/" + zl).catch(function () { return null; }) : Promise.resolve(null);
    ziel.then(function (e) { return e || api("POST", "/api/einsaetze", { start: new Date().toISOString() }); })
      .then(function (e) {
        return textBaustein(e.id, text, abschnitt).then(function () { return oeffneEinsatz(e.id); });
      })
      .then(function () { toast("Baustein übernommen"); }, function (err) { toast("Übernahme fehlgeschlagen: " + (err && err.message)); });
  }

  /* ---------- Start ---------- */
  if (location.hash) { try { history.replaceState(null, "", location.pathname + location.search); } catch (e) {} }
  idbAlle().then(function (a) { ausstehend = a; }).then(function () {
    return api("GET", "/api/ich").then(nachAnmeldung, function (err) {
      if (err.status === 401) zeigeLogin();
      else {
        // Server nicht erreichbar: Übersicht mit Hinweis, Aufnahmen bleiben gemerkt
        angemeldet = true; zeige("liste");
        $("serverstatus").textContent = "Server nicht erreichbar – bitte Verbindung prüfen (im Werks-WLAN ist die Adresse gesperrt, Mobilfunk nutzen).";
        zeichneAusstehendHinweis();
        setTimeout(function () { location.reload(); }, 30000);
      }
    });
  });

  if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () { navigator.serviceWorker.register("sw.js").catch(function () {}); });
  }
})();
