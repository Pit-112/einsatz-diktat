// Einsatz-Diktat – Server-Version. Aufnahme im Browser, Umwandlung auf dem eigenen Server.
(function () {
  "use strict";

  var VERSION = "S7";
  var ABSCHNITTE = ["Allgemein", "Alarmierung", "Lage", "Maßnahmen", "Stoffe/Messungen", "Personen", "Schäden/Umwelt", "Übergabe", "Ansprechpartner"];
  var ABLAUF = ["Alarmierung", "Lage", "Maßnahmen"];        // oben, mit Pfeilen
  var UEBRIGE = ABSCHNITTE.filter(function (a) { return ABLAUF.indexOf(a) < 0; });
  var ZULETZT_KEY = "einsatzDiktat.server.zuletzt";
  // Bezeichnungen je Bereich
  var ART = {
    einsatz: { zurueck: "‹ Übersicht", kopieren: "Für Copilot kopieren", wort: "Einsatz", farbe: "#b01e1e" },
    uebung: { zurueck: "‹ Übungen", kopieren: "Für Copilot kopieren", wort: "Übung", farbe: "#f4c20d" },
    doku: { zurueck: "‹ Doku", kopieren: "Für KI kopieren", wort: "Doku", farbe: "#1f5fa8" },
    aufgaben: { zurueck: "‹ Übersicht", kopieren: "Offene für Copilot kopieren", wort: "Aufgaben", farbe: "#6b3fa0" }
  };
  var WATCH = "⌚ Apple Watch";
  function artVon(e) { return ART[e && e.art] ? e.art : "einsatz"; }

  var liste = [];          // Einsätze bzw. Dokus der aktuellen Übersicht
  var listenArt = "einsatz"; // welche Übersicht zuletzt gezeigt wurde
  var offen = null;        // geöffneter Einsatz inkl. bausteine
  var ausstehend = [];     // noch nicht hochgeladene Aufnahmen/Texte (IndexedDB)
  var angemeldet = false;
  var ich = null;          // { name, admin, muss_aendern }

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
        if (r.status === 403 && j && /Start-Passwort/.test(j.detail || "")) zeigePasswort(true);
        if (!r.ok) throw new ApiFehler(r.status, (j && j.detail) || ("Fehler " + r.status));
        return j;
      });
    }, function () { throw new ApiFehler(0, "Server nicht erreichbar"); });
  }
  function istNetzfehler(err) { return !err || err.status === 0 || err.status >= 500 || err.status === 429 || err.status === 401 || err.status === 403; }

  /* ---------- Ansichten ---------- */
  function zeige(name) {
    ["login", "passwort", "einstellungen", "liste", "dokuliste", "uebungsliste", "einsatz"].forEach(function (n) { $("ansicht-" + n).classList.toggle("versteckt", n !== name); });
    window.scrollTo(0, 0);
    var art = name === "dokuliste" ? "doku" : name === "uebungsliste" ? "uebung" : (name === "einsatz" ? artVon(offen) : "einsatz");
    var meta = document.querySelector('meta[name="theme-color"]'); if (meta) meta.content = ART[art].farbe;
  }
  function zeigeLogin() {
    angemeldet = false; ich = null; stoppeEreignisse();
    zeige("login"); $("loginPasswort").value = "";
  }
  function zeigeListe() {
    offen = null; listenArt = "einsatz"; zeige("liste");
    ladeListe(); ladeStatus();
  }
  function ladeAufgabenZahl() {
    return api("GET", "/api/aufgaben").then(function (a) {
      $("aufgabenOffen").textContent = a.offen ? a.offen + " offen" : "keine offenen";
    }, function () {});
  }
  $("zurAufgaben").onclick = function () {
    api("GET", "/api/aufgaben").then(function (a) { return oeffneEinsatz(a.id); }, function (err) { toast(err.message); });
  };
  function zeigeDokuListe() {
    offen = null; listenArt = "doku"; zeige("dokuliste");
    ladeListe();
  }
  function zeigeUebungsListe() {
    offen = null; listenArt = "uebung"; zeige("uebungsliste");
    ladeListe();
  }
  // Aus der gemischten Startübersicht geöffnet → dorthin zurück, sonst in die Liste der Kategorie.
  function zurUebersicht(art) {
    if (listenArt === "einsatz") zeigeListe();
    else if (art === "doku") zeigeDokuListe(); else if (art === "uebung") zeigeUebungsListe(); else zeigeListe();
  }
  function oeffneEinsatz(id) {
    return api("GET", "/api/einsaetze/" + id).then(function (e) {
      if (e.art !== "doku") setzeZuletzt(id);
      offen = e;
      var art = artVon(e), a = ART[art];
      $("ansicht-einsatz").classList.toggle("doku", art === "doku");
      $("ansicht-einsatz").classList.toggle("uebung", art === "uebung");
      $("ansicht-einsatz").classList.toggle("aufgaben", art === "aufgaben");
      $("abschnittBereich").classList.toggle("versteckt", art === "doku" || art === "aufgaben");
      $("umbenennen").classList.toggle("versteckt", art === "aufgaben");
      $("verlaufTitel").textContent = art === "aufgaben" ? "Aufgaben" : "Verlauf";
      $("verlaufZusatz").textContent = art === "aufgaben" ? " · offene oben" : " · neueste oben";
      $("uebungBereich").classList.toggle("versteckt", art !== "uebung");
      $("zurueck").textContent = listenArt === "einsatz" ? "‹ Übersicht" : a.zurueck;
      $("kopieren").textContent = a.kopieren;
      $("einsatzLoeschen").textContent = art === "aufgaben" ? "Erledigte Aufgaben löschen" : a.wort + " löschen";
      if (art === "uebung") zeichneUebung();
      $("mic").textContent = "Diktieren";
      zeige("einsatz");
      $("live").textContent = ""; $("eingabe").value = "";
      zeichneAbschnitte(); zeichneVerlauf();
      try { history.pushState({ einsatz: id }, "", "#einsatz"); } catch (err) {}
    }, function (err) { toast(err.message); });
  }
  window.addEventListener("popstate", function () {
    if (!$("ansicht-einsatz").classList.contains("versteckt")) zurUebersicht(offen && offen.art);
  });

  /* ---------- Anmeldung ---------- */
  $("loginForm").onsubmit = function (ev) {
    ev.preventDefault();
    $("loginFehler").textContent = ""; $("loginKnopf").disabled = true;
    api("POST", "/api/anmelden", { name: $("loginName").value.trim(), passwort: $("loginPasswort").value })
      .then(function (j) { $("loginPasswort").value = ""; angemeldetAls(j); },
            function (err) { $("loginFehler").textContent = err.message; })
      .then(function () { $("loginKnopf").disabled = false; });
  };
  $("abmelden").onclick = function () {
    api("POST", "/api/abmelden").catch(function () {}).then(zeigeLogin);
  };
  function angemeldetAls(j) {
    ich = j;
    if (j && j.muss_aendern) zeigePasswort(true);
    else nachAnmeldung();
  }
  function nachAnmeldung() {
    if (angemeldet) { zeigeListe(); return; }
    angemeldet = true;
    starteEreignisse();
    zeigeListe();
    uebernahmeAusUrl();
    ausstehendeSenden();
  }

  /* ---------- Passwort ändern ---------- */
  var passwortPflicht = false;
  function zeigePasswort(pflicht) {
    passwortPflicht = !!pflicht;
    if (pflicht) { angemeldet = false; stoppeEreignisse(); }
    zeige("passwort");
    $("passwortPflicht").classList.toggle("versteckt", !pflicht);
    $("passwortZurueck").classList.toggle("versteckt", !!pflicht);
    $("passwortAbmeldenReihe").classList.toggle("versteckt", !pflicht);
    $("passwortSub").textContent = ich ? ich.name : "";
    $("passwortName").value = ich ? ich.name : "";
    ["passwortAlt", "passwortNeu", "passwortNeu2"].forEach(function (id) { $(id).value = ""; });
    $("passwortFehler").textContent = "";
  }
  $("passwortForm").onsubmit = function (ev) {
    ev.preventDefault();
    var neu = $("passwortNeu").value;
    if (neu !== $("passwortNeu2").value) { $("passwortFehler").textContent = "Die neuen Passwörter stimmen nicht überein."; return; }
    if (neu.length < 10) { $("passwortFehler").textContent = "Mindestens 10 Zeichen."; return; }
    $("passwortFehler").textContent = ""; $("passwortKnopf").disabled = true;
    api("POST", "/api/passwort", { alt: $("passwortAlt").value, neu: neu })
      .then(function (j) {
        ich = j; toast("Passwort geändert");
        if (passwortPflicht) { passwortPflicht = false; nachAnmeldung(); } else zeigeEinstellungen();
      }, function (err) { $("passwortFehler").textContent = err.message; })
      .then(function () { $("passwortKnopf").disabled = false; });
  };
  $("passwortZurueck").onclick = function () { zeigeEinstellungen(); };
  $("passwortAbmelden").onclick = function () { api("POST", "/api/abmelden").catch(function () {}).then(zeigeLogin); };

  /* ---------- Einstellungen und Benutzerverwaltung ---------- */
  function zeigeEinstellungen() {
    zeige("einstellungen");
    $("einstellungenSub").textContent = ich ? ("Angemeldet als " + ich.name + (ich.admin ? " · Administrator" : "")) : "";
    $("adminBereich").classList.toggle("versteckt", !(ich && ich.admin));
    $("startPasswortBox").classList.add("versteckt");
    $("benutzerFehler").textContent = "";
    $("schluesselNeuBox").classList.add("versteckt");
    ladeSchluessel();
    if (ich && ich.admin) { ladeBenutzer(); ladeUpdateZustand(true); }
  }

  /* ---------- Schlüssel für den Kurzbefehl (Apple Watch) ---------- */
  function ladeSchluessel() {
    return api("GET", "/api/schluessel").then(function (l) {
      var box = $("schluesselListe"); box.innerHTML = "";
      l.forEach(function (s) {
        var k = document.createElement("div"); k.className = "schluessel";
        var n = document.createElement("div"); n.className = "s-name"; n.textContent = s.name; k.appendChild(n);
        var m = document.createElement("div"); m.className = "s-meta";
        m.textContent = "Erzeugt " + zeitText(s.erstellt) + " · zuletzt benutzt: " + zeitText(s.zuletzt); k.appendChild(m);
        var kn = document.createElement("div"); kn.className = "b-knoepfe";
        kn.appendChild(sicherKnopf("Widerrufen", function () {
          api("DELETE", "/api/schluessel/" + s.id).then(function () { toast("Schlüssel widerrufen"); ladeSchluessel(); }, function (err) { toast(err.message); });
        }));
        k.appendChild(kn); box.appendChild(k);
      });
    }, function () {});
  }
  $("schluesselNeu").onclick = function () {
    $("schluesselNeu").disabled = true;
    api("POST", "/api/schluessel", { name: "Apple Watch" }).then(function (s) {
      var box = $("schluesselNeuBox"); box.innerHTML = "";
      var a = document.createElement("div"); a.textContent = "Neuer Schlüssel (wird nur jetzt angezeigt):";
      var p = document.createElement("div"); p.className = "pw lang"; p.textContent = s.schluessel;
      box.appendChild(a); box.appendChild(p);
      var r = document.createElement("div"); r.className = "reihe";
      var kopie = document.createElement("button"); kopie.type = "button"; kopie.className = "btn"; kopie.textContent = "Schlüssel kopieren";
      kopie.onclick = function () { kopieren("Bearer " + s.schluessel).then(function () { toast("Kopiert – im Kurzbefehl beim Header „Authorization“ einfügen"); }, function () { toast("Kopieren nicht möglich"); }); };
      r.appendChild(kopie); box.appendChild(r);
      var h = document.createElement("div"); h.className = "hinweis"; h.style.marginTop = "10px";
      h.textContent = "Jetzt kopieren und dann der Anleitung folgen. Den Schlüssel kann später niemand mehr anzeigen – bei Verlust einfach widerrufen und neu erzeugen.";
      box.appendChild(h);
      var an = document.createElement("a"); an.className = "btn link-knopf"; an.href = "anleitung.html"; an.textContent = "Schritt-für-Schritt-Anleitung öffnen";
      var r2 = document.createElement("div"); r2.className = "reihe"; r2.appendChild(an); box.appendChild(r2);
      box.classList.remove("versteckt");
      box.scrollIntoView({ behavior: "smooth", block: "start" });
      ladeSchluessel();
    }, function (err) { toast(err.message); }).then(function () { $("schluesselNeu").disabled = false; });
  };

  /* ---------- App-Update (wie Zeiterfassung/BVD: suchen, dann aktualisieren) ---------- */
  var updateTimer = null, updateVorher = null;
  function kurz(c) { return c ? String(c).slice(0, 7) : "?"; }
  function zeigeStand(z) {
    $("updateStand").textContent = "Installiert: Version " + (z.version || "?") + " · Stand " + kurz(z.commit) +
      (z.datum ? " vom " + datum(new Date(z.datum)) : "") + (z.zweig ? " · Zweig " + z.zweig : "");
  }
  function zeigeProtokoll(z) {
    var p = $("updateProtokoll");
    p.classList.toggle("versteckt", !(z.protokoll && z.protokoll.length));
    p.textContent = (z.protokoll || []).join("\n");
  }
  function ladeUpdateZustand(beimOeffnen) {
    return api("GET", "/api/admin/update/zustand").then(function (z) {
      zeigeStand({ version: z.version, commit: z.commit });
      if (z.zustand === "wartet" || z.zustand === "laeuft") { setzeUpdateInfo("Update läuft … die App lädt danach neu."); zeigeProtokoll(z); starteUpdateAbfrage(); }
      else if (beimOeffnen && z.zustand === "fehler") { setzeUpdateInfo("Letztes Update ist fehlgeschlagen (" + zeitText(z.ende) + ")."); zeigeProtokoll(z); }
      return z;
    }, function () {});
  }
  function setzeUpdateInfo(text, liste) {
    var box = $("updateInfo"); box.innerHTML = "";
    if (text) { var d = document.createElement("div"); d.className = "warnung"; d.textContent = text; box.appendChild(d); }
    if (liste && liste.length) {
      var ul = document.createElement("ul"); ul.className = "aenderungen";
      liste.forEach(function (a) { var li = document.createElement("li"); li.textContent = a.titel; ul.appendChild(li); });
      box.appendChild(ul);
    }
  }
  $("updateSuchen").onclick = function () {
    $("updateSuchen").disabled = true; setzeUpdateInfo("Suche nach Updates …");
    api("GET", "/api/admin/update").then(function (u) {
      zeigeStand(u);
      if (u.fehler) { setzeUpdateInfo(u.fehler); $("updateStarten").classList.add("versteckt"); return; }
      if (!u.neu) { setzeUpdateInfo("Die App ist aktuell."); $("updateStarten").classList.add("versteckt"); return; }
      setzeUpdateInfo("Neue Version verfügbar (" + kurz(u.neu) + ")" + (u.aenderungen.length ? ":" : "."), u.aenderungen);
      $("updateStarten").classList.remove("versteckt");
    }, function (err) { setzeUpdateInfo(err.message); })
      .then(function () { $("updateSuchen").disabled = false; });
  };
  $("updateStarten").onclick = function () {
    $("updateStarten").disabled = true;
    api("GET", "/api/admin/update/zustand").then(function (z) { updateVorher = z.commit; })
      .then(function () { return api("POST", "/api/admin/update"); })
      .then(function () {
        $("updateStarten").classList.add("versteckt");
        setzeUpdateInfo("Update läuft: Backup, neuer Code, Neustart. Das dauert 1–3 Minuten, die App lädt danach von selbst neu.");
        starteUpdateAbfrage();
      }, function (err) { setzeUpdateInfo(err.message); })
      .then(function () { $("updateStarten").disabled = false; });
  };
  function starteUpdateAbfrage() {
    if (updateTimer) return;
    updateTimer = setInterval(function () {
      api("GET", "/api/admin/update/zustand").then(function (z) {
        zeigeProtokoll(z);
        if (z.zustand === "fertig" && (!updateVorher || z.commit !== updateVorher)) {
          stoppeUpdateAbfrage(); setzeUpdateInfo("Update fertig – App wird neu geladen …");
          setTimeout(function () { location.reload(); }, 1500);
        } else if (z.zustand === "fertig") {
          stoppeUpdateAbfrage(); setzeUpdateInfo("Update fertig, es gab keine Änderungen."); zeigeStand(z);
        } else if (z.zustand === "fehler") {
          stoppeUpdateAbfrage(); setzeUpdateInfo("Update fehlgeschlagen – die bisherige Version läuft weiter. Protokoll:");
        }
      }, function () { /* Server startet gerade neu */ });
    }, 3000);
  }
  function stoppeUpdateAbfrage() { if (updateTimer) { clearInterval(updateTimer); updateTimer = null; } }
  $("einstellungenKnopf").onclick = zeigeEinstellungen;
  $("einstellungenZurueck").onclick = function () { stoppeUpdateAbfrage(); zeigeListe(); };
  $("eigenesPasswort").onclick = function () { zeigePasswort(false); };

  function ladeBenutzer() {
    return api("GET", "/api/admin/benutzer").then(zeichneBenutzer, function (err) { toast(err.message); });
  }
  function zeitText(iso) { if (!iso) return "noch nie"; var d = new Date(iso); return datum(d) + " " + uhrzeit(d); }
  function zeichneBenutzer(l) {
    var box = $("benutzerListe"); box.innerHTML = "";
    $("benutzerAnzahl").textContent = "(" + l.length + ")";
    l.forEach(function (b) {
      var k = document.createElement("div"); k.className = "benutzer";
      var n = document.createElement("div"); n.className = "b-name"; n.textContent = b.name;
      if (b.admin) { var t = document.createElement("span"); t.className = "tag"; t.textContent = "Admin"; n.appendChild(t); }
      if (ich && b.name === ich.name) { var d = document.createElement("span"); d.className = "zustand"; d.textContent = "du"; n.appendChild(d); }
      k.appendChild(n);
      var m = document.createElement("div"); m.className = "b-meta";
      m.textContent = b.muss_aendern ? "Hat sich noch nicht mit eigenem Passwort angemeldet"
                                     : "Letzte Anmeldung: " + zeitText(b.letzte_anmeldung);
      k.appendChild(m);
      if (b.start_passwort) {
        var s = document.createElement("div"); s.className = "b-meta"; s.textContent = "Start-Passwort:"; k.appendChild(s);
        var pw = document.createElement("div"); pw.className = "pw"; pw.textContent = b.start_passwort; k.appendChild(pw);
      }
      var kn = document.createElement("div"); kn.className = "b-knoepfe";
      if (!(ich && b.name === ich.name)) {
        kn.appendChild(sicherKnopf("Neues Start-Passwort", function () {
          api("POST", "/api/admin/benutzer/" + encodeURIComponent(b.name) + "/zuruecksetzen")
            .then(function (j) { zeigeStartPasswort(j.name, j.start_passwort); ladeBenutzer(); }, function (err) { toast(err.message); });
        }));
        kn.appendChild(sicherKnopf(b.admin ? "Admin-Recht entziehen" : "Zum Admin machen", function () {
          api("PATCH", "/api/admin/benutzer/" + encodeURIComponent(b.name), { admin: !b.admin })
            .then(ladeBenutzer, function (err) { toast(err.message); });
        }));
        kn.appendChild(sicherKnopf("Löschen", function () {
          api("DELETE", "/api/admin/benutzer/" + encodeURIComponent(b.name))
            .then(function () { toast(b.name + " gelöscht"); ladeBenutzer(); }, function (err) { toast(err.message); });
        }));
      }
      if (kn.childNodes.length) k.appendChild(kn);
      box.appendChild(k);
    });
  }
  // Knopf mit Rückfrage: erster Tipp „Wirklich?“, zweiter Tipp führt aus
  function sicherKnopf(text, fn) {
    var bereit = false, k = miniKnopf(text, function () {
      if (!bereit) { bereit = true; k.textContent = "Wirklich?"; setTimeout(function () { bereit = false; k.textContent = text; }, 3000); return; }
      bereit = false; k.textContent = text; fn();
    });
    return k;
  }
  function zeigeStartPasswort(name, pw) {
    var box = $("startPasswortBox"); box.innerHTML = "";
    var a = document.createElement("div"); a.textContent = "Start-Passwort für " + name + ":";
    var p = document.createElement("div"); p.className = "pw"; p.textContent = pw;
    var h = document.createElement("div"); h.className = "hinweis"; h.style.marginTop = "4px";
    h.textContent = "Persönlich oder per Messenger weitergeben. " + name + " muss es bei der ersten Anmeldung ändern.";
    box.appendChild(a); box.appendChild(p); box.appendChild(h);
    var r = document.createElement("div"); r.className = "reihe";
    var kopie = document.createElement("button"); kopie.type = "button"; kopie.className = "btn"; kopie.textContent = "Zugangsdaten kopieren";
    kopie.onclick = function () {
      var text = "Einsatz-Diktat\n" + location.origin + "\nBenutzer: " + name + "\nStart-Passwort: " + pw;
      (navigator.clipboard ? navigator.clipboard.writeText(text) : Promise.reject())
        .then(function () { toast("Kopiert"); }, function () { toast("Kopieren nicht möglich – bitte abschreiben"); });
    };
    r.appendChild(kopie); box.appendChild(r);
    box.classList.remove("versteckt");
    box.scrollIntoView({ behavior: "smooth", block: "center" });
  }
  $("benutzerForm").onsubmit = function (ev) {
    ev.preventDefault();
    $("benutzerFehler").textContent = ""; $("benutzerKnopf").disabled = true;
    api("POST", "/api/admin/benutzer", { name: $("benutzerName").value.trim(), admin: $("benutzerAdmin").checked })
      .then(function (j) {
        $("benutzerName").value = ""; $("benutzerAdmin").checked = false;
        zeigeStartPasswort(j.name, j.start_passwort); ladeBenutzer();
      }, function (err) { $("benutzerFehler").textContent = err.message; })
      .then(function () { $("benutzerKnopf").disabled = false; });
  };

  /* ---------- Übersicht: letzte 5, ältere in einer scrollbaren Liste ---------- */
  var LETZTE = 5;
  function listenFelder(art) {
    if (art === "uebung") return { letzte: $("uebungListe"), archiv: $("uebungArchiv"), bereich: $("uebungArchivBereich"), anzahl: $("uebungArchivAnzahl"),
      leer: "Noch keine Alarmübungen. Mit „+ Neue Alarmübung“ beginnen.", eins: " Baustein", mehr: " Bausteine" };
    return art === "doku"
      ? { letzte: $("dokuListe"), archiv: $("dokuArchiv"), bereich: $("dokuArchivBereich"), anzahl: $("dokuArchivAnzahl"),
          leer: "Noch keine Dokus. Mit „+ Neue Doku“ beginnen.", eins: " Block", mehr: " Blöcke" }
      : { letzte: $("einsatzListe"), archiv: $("einsatzArchiv"), bereich: $("einsatzArchivBereich"), anzahl: $("einsatzArchivAnzahl"),
          leer: "Noch keine Einträge. Mit „+ Neuer Einsatz“, Alarmübung oder Doku beginnen.", eins: " Baustein", mehr: " Bausteine", gemischt: true };
  }
  // Startseite: alle Kategorien gemischt, zuletzt bearbeitet oben (Server sortiert nach `aktiv`).
  function ladeListe() {
    var art = listenArt;
    if (art === "einsatz") ladeAufgabenZahl();
    return api("GET", "/api/einsaetze?art=" + (art === "einsatz" ? "alle" : art)).then(function (l) { if (art === listenArt) { liste = l; zeichneEinsatzListe(); } },
      function (err) { if (err.status !== 401) listenFelder(art).letzte.innerHTML = '<div class="leerhinweis">Server nicht erreichbar.</div>'; });
  }
  function zeichneEinsatzListe() {
    var f = listenFelder(listenArt);
    f.letzte.innerHTML = ""; f.archiv.innerHTML = "";
    if (listenArt === "einsatz") zeichneAusstehendHinweis();
    f.bereich.classList.toggle("versteckt", liste.length <= LETZTE);
    f.anzahl.textContent = liste.length > LETZTE ? "(" + (liste.length - LETZTE) + ")" : "";
    if (!liste.length) { f.letzte.innerHTML = '<div class="leerhinweis">' + f.leer + '</div>'; return; }
    var zl = listenArt === "einsatz" ? zuletzt() : null;
    liste.forEach(function (e, i) {
      var art = artVon(e), b = document.createElement("button"); b.type = "button";
      b.className = "einsatz" + (f.gemischt ? " kat-" + art : "") + (e.id === zl ? " aktuell" : "");
      var t = document.createElement("div"); t.className = "e-titel";
      if (f.gemischt) { var k = document.createElement("span"); k.className = "kat"; k.textContent = ART[art].wort; t.appendChild(k); }
      t.appendChild(document.createTextNode(e.titel));
      var m = document.createElement("div"); m.className = "e-meta";
      var n = e.anzahl + ausstehend.filter(function (a) { return a.einsatzId === e.id; }).length;
      var eins = art === "doku" ? " Block" : f.eins, mehr = art === "doku" ? " Blöcke" : f.mehr;
      var akt = new Date(e.aktiv || e.start), zeitText = f.gemischt ? "zuletzt " + datum(akt) + " " + uhrzeit(akt) : datum(new Date(e.start));
      m.textContent = zeitText + " · " + n + (n === 1 ? eins : mehr) + teilnehmerKurz(e) + (e.quelle === "watch" ? " · " + WATCH : "") + (e.id === zl ? " · zuletzt geöffnet" : "");
      var l = document.createElement("div"); l.className = "e-letzt"; l.textContent = e.letzter_text || "–";
      b.appendChild(t); b.appendChild(m); b.appendChild(l);
      b.onclick = function () { oeffneEinsatz(e.id); };
      (i < LETZTE ? f.letzte : f.archiv).appendChild(b);
    });
    f.archiv.scrollTop = 0;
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

  /* ---------- Alarmübung: Teilnehmer und Haken ---------- */
  var UEBUNG_HAKEN = { sammelplatz_vollstaendig: "hakenSammelplatz", werkschutz_vor_ort: "hakenWerkschutz", strassen_abgesperrt: "hakenStrassen" };
  var UEBUNG_ZAHLEN = { teilnehmer_intern: "teilnehmerIntern", teilnehmer_kontraktoren: "teilnehmerKontraktoren" };
  function angabenVon(e) {
    var a = (e && e.angaben) || {}, r = {};
    Object.keys(UEBUNG_ZAHLEN).forEach(function (k) { r[k] = typeof a[k] === "number" ? a[k] : null; });
    Object.keys(UEBUNG_HAKEN).forEach(function (k) { r[k] = !!a[k]; });
    return r;
  }
  function teilnehmerKurz(e) {
    if (!e || e.art !== "uebung") return "";
    var a = angabenVon(e);
    if (a.teilnehmer_intern === null && a.teilnehmer_kontraktoren === null) return "";
    return " · " + ((a.teilnehmer_intern || 0) + (a.teilnehmer_kontraktoren || 0)) + " Teilnehmer";
  }
  function zeichneUebung() {
    if (!offen) return;
    var a = angabenVon(offen);
    Object.keys(UEBUNG_ZAHLEN).forEach(function (k) { var el = $(UEBUNG_ZAHLEN[k]); if (document.activeElement !== el) el.value = a[k] === null ? "" : a[k]; });
    Object.keys(UEBUNG_HAKEN).forEach(function (k) { $(UEBUNG_HAKEN[k]).checked = a[k]; });
    var summe = (a.teilnehmer_intern || 0) + (a.teilnehmer_kontraktoren || 0);
    $("teilnehmerSumme").textContent = (a.teilnehmer_intern === null && a.teilnehmer_kontraktoren === null) ? "" : "Gesamt: " + summe + " Teilnehmer";
  }
  var angabenTimer = null;
  function speichereAngaben(sofort) {
    if (!offen || offen.art !== "uebung") return;
    var e = offen;
    clearTimeout(angabenTimer);
    angabenTimer = setTimeout(function () {
      api("PATCH", "/api/einsaetze/" + e.id, { angaben: angabenVon(e) })
        .then(function (r) { if (offen && offen.id === e.id) { offen.angaben = r.angaben; } }, function (err) { toast("Nicht gespeichert: " + err.message); });
    }, sofort ? 0 : 500);
  }
  function setzeAngabe(k, wert) {
    if (!offen) return;
    offen.angaben = angabenVon(offen); offen.angaben[k] = wert;
    zeichneUebung();
  }
  Array.prototype.forEach.call(document.querySelectorAll(".z-knopf"), function (b) {
    b.onclick = function () {
      if (!offen) return;
      var k = b.getAttribute("data-feld"), alt = angabenVon(offen)[k] || 0;
      setzeAngabe(k, Math.max(0, Math.min(9999, alt + Number(b.getAttribute("data-schritt")))));
      speichereAngaben(false);
    };
  });
  Object.keys(UEBUNG_ZAHLEN).forEach(function (k) {
    var el = $(UEBUNG_ZAHLEN[k]);
    el.oninput = function () {
      var t = el.value.trim(), n = t === "" ? null : Math.max(0, Math.min(9999, Math.round(Number(t))));
      if (t !== "" && isNaN(n)) return;
      setzeAngabe(k, n); speichereAngaben(false);
    };
    el.onblur = function () { zeichneUebung(); };
  });
  Object.keys(UEBUNG_HAKEN).forEach(function (k) {
    $(UEBUNG_HAKEN[k]).onchange = function () { setzeAngabe(k, $(UEBUNG_HAKEN[k]).checked); speichereAngaben(true); };
  });

  /* ---------- Einsatz ---------- */
  function zeichneEinsatzKopf() {
    if (!offen) return;
    $("einsatzTitel").textContent = offen.titel;
    var n = offen.bausteine.length + ausstehendFuer(offen.id).length;
    var doku = offen.art === "doku";
    if (offen.art === "aufgaben") {
      var erl = offen.bausteine.filter(function (b) { return b.erledigt; }).length;
      $("einsatzSub").textContent = (n - erl) + " offen · " + erl + " erledigt";
      return;
    }
    $("einsatzSub").textContent = datum(new Date(offen.start)) + " " + uhrzeit(new Date(offen.start)) + " · " + n +
      (doku ? (n === 1 ? " Block" : " Blöcke") : (n === 1 ? " Baustein" : " Bausteine")) + (offen.quelle === "watch" ? " · " + WATCH : "");
  }
  function zeichneAbschnitte() {
    if (!offen) return;
    function chip(a) {
      var b = document.createElement("button");
      b.type = "button"; b.className = "chip" + (a === offen.abschnitt ? " aktiv" : ""); b.textContent = a;
      b.onclick = function () {
        offen.abschnitt = a; zeichneAbschnitte();
        api("PATCH", "/api/einsaetze/" + offen.id, { abschnitt: a }).catch(function () {});
      };
      return b;
    }
    var ablauf = $("ablauf"); ablauf.innerHTML = "";
    ABLAUF.forEach(function (a, i) {
      if (i) { var p = document.createElement("span"); p.className = "pfeil"; p.textContent = "→"; ablauf.appendChild(p); }
      ablauf.appendChild(chip(a));
    });
    var box = $("abschnitte"); box.innerHTML = "";
    UEBRIGE.forEach(function (a) { box.appendChild(chip(a)); });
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
    var aufg = offen.art === "aufgaben";
    function erledigt(x) { return !!(x.server && x.server.erledigt); }
    var offenZahl = eintraege.filter(function (x) { return !erledigt(x); }).length;
    $("anzahl").textContent = aufg ? "(" + offenZahl + " offen)" : (eintraege.length ? "(" + eintraege.length + ")" : "");
    if (!eintraege.length) {
      box.innerHTML = '<div class="leerhinweis">' + (offen.art === "doku" ? "Noch keine Textblöcke. „Diktieren“ tippen und lossprechen."
        : aufg ? "Keine Aufgaben. „Diktieren“ tippen – jede Aufnahme wird eine Aufgabe."
        : "Noch keine Bausteine. Abschnitt wählen und „Diktieren“ tippen.") + '</div>';
      return;
    }
    if (aufg) {
      eintraege.filter(function (x) { return !erledigt(x); }).forEach(function (x) { box.appendChild(x.server ? serverBaustein(x.server) : lokalerBaustein(x.lokal)); });
      var fertig = eintraege.filter(erledigt);
      if (fertig.length) {
        var t = document.createElement("div"); t.className = "trenner"; t.textContent = "Erledigt (" + fertig.length + ")"; box.appendChild(t);
        fertig.forEach(function (x) { box.appendChild(serverBaustein(x.server)); });
      }
    } else eintraege.forEach(function (x) { box.appendChild(x.server ? serverBaustein(x.server) : lokalerBaustein(x.lokal)); });
    neuesteId = null;
  }

  function kopfZeile(zeit, abschnitt, zustand, zustandFehler, quelle) {
    var kopf = document.createElement("div"); kopf.className = "kopf";
    var links = document.createElement("span");
    if (offen && offen.art === "aufgaben") {
      links.appendChild(document.createTextNode(datum(new Date(zeit)).slice(0, 6) + " " + uhrzeit(new Date(zeit))));
    } else if (offen && offen.art === "doku") {
      var tg = document.createElement("span"); tg.className = "tag"; tg.textContent = "Textblock"; links.appendChild(tg);
    } else {
      links.appendChild(document.createTextNode(uhrzeit(new Date(zeit)) + " · "));
      var tag = document.createElement("span"); tag.className = "tag"; tag.textContent = abschnitt; links.appendChild(tag);
    }
    if (quelle === "watch") {
      links.appendChild(document.createTextNode(" "));
      var w = document.createElement("span"); w.className = "tag watch"; w.textContent = WATCH; links.appendChild(w);
    }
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
    el.className = "nachricht" + (inArbeit ? " laeuft" : "") + (fehler ? " leer" : "") + (b.id === neuesteId ? " neu" : "") + (b.erledigt ? " erledigt" : "");
    var k = kopfZeile(b.zeit, b.abschnitt, inArbeit ? ZUSTAND[b.status] : (fehler ? "Fehler" : ""), fehler, b.quelle);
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
    if (offen && offen.art === "aufgaben") {
      var haken = document.createElement("input"); haken.type = "checkbox"; haken.className = "aufgabe-haken";
      haken.checked = !!b.erledigt; haken.disabled = inArbeit || fehler;
      haken.setAttribute("aria-label", "Erledigt");
      haken.onchange = function () {
        b.erledigt = haken.checked ? 1 : 0; zeichneVerlauf();
        api("PATCH", "/api/bausteine/" + b.id, { erledigt: haken.checked }).then(function () { toast(haken.checked ? "Erledigt" : "Wieder offen"); ladeOffen(); },
          function (err) { toast(err.message); ladeOffen(); });
      };
      var textTeil = document.createElement("div"); textTeil.className = "a-text";
      textTeil.appendChild(k.kopf); textTeil.appendChild(inhalt);
      el.appendChild(haken); el.appendChild(textTeil);
      return el;
    }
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
        var abschnitt = offen.abschnitt, angaben = offen.angaben; offen = e; offen.abschnitt = abschnitt;
        if (angabenTimer) offen.angaben = angaben; else if (offen.art === "uebung") zeichneUebung();
        zeichneVerlauf(); meldeFertigeTexte(e);
      }
    }, function (err) { if (err.status === 404) { var art = offen && offen.art; toast("Wurde gelöscht"); zurUebersicht(art); } });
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
        setStatus(offen && (offen.art === "doku" || offen.art === "aufgaben") ? "Aufnahme läuft …" : "Aufnahme läuft – Abschnitt: " + aufnahmeInfo.abschnitt);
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
    var zeilen = [], fertige = e.bausteine.filter(function (b) { return b.status === "fertig" && b.text; });
    if (e.art === "doku") {
      if (fuerCopilot) zeilen.push("Verarbeite die folgenden diktierten Textblöcke zu einem gut gegliederten Eintrag für eine Wissensdatenbank " +
        "(Überschriften, Stichpunkte, Fachbegriffe beibehalten). Erfinde nichts hinzu und markiere Unklares mit [?]:", "");
      zeilen.push("DOKU: " + e.titel, "");
      fertige.forEach(function (b, i) { zeilen.push("--- Block " + (i + 1) + " ---", b.text, ""); });
      return zeilen.join("\n").trim();
    }
    if (e.art === "aufgaben") {
      var offene = fertige.filter(function (b) { return !b.erledigt; }), jetzt = new Date();
      if (fuerCopilot) {
        zeilen.push("Hier sind meine offenen Aufgaben (Stand " + datum(jetzt) + " " + uhrzeit(jetzt) + "). Ordne sie nach Dringlichkeit und schlage eine sinnvolle Reihenfolge vor:", "");
        offene.forEach(function (b) { zeilen.push("- " + b.text + " (notiert " + datum(new Date(b.zeit)) + ")"); });
      } else {
        zeilen.push("AUFGABEN – Stand " + datum(jetzt) + " " + uhrzeit(jetzt), "");
        fertige.forEach(function (b) { zeilen.push((b.erledigt ? "[x] " : "[ ] ") + b.text + " (notiert " + datum(new Date(b.zeit)) + ")"); });
      }
      return zeilen.join("\n");
    }
    if (e.art === "uebung") {
      var a = angabenVon(e);
      function zahl(n) { return n === null ? "nicht angegeben" : String(n); }
      function jn(b) { return b ? "ja" : "nein"; }
      if (fuerCopilot) zeilen.push("Erstelle den Bericht zur Alarmübung aus den folgenden Angaben und Diktat-Bausteinen " +
        "(Datum und Uhrzeit = Zeitpunkt des Diktats, Abschnitt = Zuordnung beim Diktieren). Bewerte den Ablauf und nenne Verbesserungspunkte:", "");
      zeilen.push("ALARMÜBUNG: " + e.titel, "Datum: " + datum(new Date(e.start)) + " " + uhrzeit(new Date(e.start)),
        "Teilnehmer firmenintern: " + zahl(a.teilnehmer_intern),
        "Teilnehmer Kontraktoren: " + zahl(a.teilnehmer_kontraktoren),
        "Teilnehmer gesamt: " + ((a.teilnehmer_intern || 0) + (a.teilnehmer_kontraktoren || 0)),
        "Sammelplatz vollständig: " + jn(a.sammelplatz_vollstaendig),
        "Werkschutz vor Ort: " + jn(a.werkschutz_vor_ort),
        "Straßen abgesperrt: " + jn(a.strassen_abgesperrt), "", "Diktat:");
    } else {
      if (fuerCopilot) zeilen.push("Erstelle den Einsatzbericht aus folgenden Diktat-Bausteinen (Datum und Uhrzeit = Zeitpunkt des Diktats, Abschnitt = Zuordnung beim Diktieren):", "");
      zeilen.push("EINSATZ-DIKTAT: " + e.titel);
    }
    fertige.forEach(function (b) {
      var d = new Date(b.zeit);
      zeilen.push("[" + datum(d) + " " + uhrzeit(d) + "] [" + b.abschnitt + "] " + b.text);
    });
    return zeilen.join("\n");
  }
  function hatInhalt(e) { return e && (e.art === "uebung" || e.bausteine.some(function (b) { return b.status === "fertig" && b.text && !(e.art === "aufgaben" && b.erledigt); })); }
  function kopieren(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) return navigator.clipboard.writeText(text);
    return new Promise(function (ok, fehler) {
      var t = document.createElement("textarea"); t.value = text; document.body.appendChild(t); t.select();
      try { document.execCommand("copy") ? ok() : fehler(); } catch (err) { fehler(err); }
      document.body.removeChild(t);
    });
  }
  $("kopieren").onclick = function () {
    if (!hatInhalt(offen)) { toast(offen && offen.art === "aufgaben" ? "Keine offenen Aufgaben" : "Keine Bausteine"); return; }
    kopieren(exportText(offen, true)).then(function () { toast(offen.art === "doku" ? "Kopiert – jetzt in Copilot / KI einfügen" : offen.art === "aufgaben" ? "Offene Aufgaben kopiert" : "Kopiert – jetzt in Copilot einfügen"); },
                                           function () { toast("Kopieren nicht möglich"); });
  };
  $("teilen").onclick = function () {
    if (!hatInhalt(offen)) { toast("Keine Bausteine"); return; }
    if (navigator.share) navigator.share({ title: offen.titel, text: exportText(offen, true) }).catch(function () {});
    else toast("Teilen wird hier nicht unterstützt");
  };
  function dateiname(e) {
    var d = new Date(e.start);
    if (e.art === "aufgaben") d = new Date();
    return ({ doku: "Doku_", uebung: "Alarmuebung_", aufgaben: "Aufgaben_" }[e.art] || "Einsatz_") + d.getFullYear() + "-" + zwei(d.getMonth() + 1) + "-" + zwei(d.getDate()) + "_" + zwei(d.getHours()) + zwei(d.getMinutes()) + ".txt";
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
    var art = offen && offen.art;
    if (location.hash === "#einsatz") { try { history.back(); return; } catch (err) {} }
    zurUebersicht(art);
  };
  $("neueDoku").onclick = function () {
    api("POST", "/api/einsaetze", { start: new Date().toISOString(), art: "doku" })
      .then(function (e) { toast("Neue Doku angelegt"); return oeffneEinsatz(e.id); },
            function (err) { toast(err.status === 0 ? "Server nicht erreichbar – Doku kann nicht angelegt werden" : err.message); });
  };
  $("zurDoku").onclick = zeigeDokuListe;
  $("zurUebung").onclick = zeigeUebungsListe;
  $("uebungZurueck").onclick = zeigeListe;
  $("neueUebung").onclick = function () {
    api("POST", "/api/einsaetze", { start: new Date().toISOString(), art: "uebung" })
      .then(function (e) { toast("Neue Alarmübung angelegt"); return oeffneEinsatz(e.id); },
            function (err) { toast(err.status === 0 ? "Server nicht erreichbar – Übung kann nicht angelegt werden" : err.message); });
  };
  $("dokuZurueck").onclick = zeigeListe;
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
    if (offen.art === "aufgaben") {
      var erl = offen.bausteine.filter(function (b) { return b.erledigt; });
      if (!erl.length) { toast("Keine erledigten Aufgaben"); return; }
      if (!loeschBereit) {
        loeschBereit = true; $("einsatzLoeschen").textContent = "Wirklich " + erl.length + " erledigte löschen?";
        setTimeout(function () { loeschBereit = false; $("einsatzLoeschen").textContent = "Erledigte Aufgaben löschen"; }, 3500); return;
      }
      loeschBereit = false; $("einsatzLoeschen").textContent = "Erledigte Aufgaben löschen";
      Promise.all(erl.map(function (b) { return api("DELETE", "/api/bausteine/" + b.id).catch(function () {}); }))
        .then(function () { toast(erl.length + " erledigte gelöscht"); ladeOffen(); });
      return;
    }
    if (!loeschBereit) {
      var wort = ART[artVon(offen)].wort;
      loeschBereit = true; $("einsatzLoeschen").textContent = { doku: "Wirklich ganze Doku löschen?", uebung: "Wirklich ganze Übung löschen?" }[offen.art] || "Wirklich ganzen Einsatz löschen?";
      setTimeout(function () { loeschBereit = false; $("einsatzLoeschen").textContent = wort + " löschen"; }, 3500); return;
    }
    loeschBereit = false;
    var id = offen.id, art = offen.art;
    $("einsatzLoeschen").textContent = ART[artVon(offen)].wort + " löschen";
    api("DELETE", "/api/einsaetze/" + id).then(function () {
      ausstehendFuer(id).forEach(function (a) { ausstehendEntfernen(a.lid); });
      toast(ART[artVon({ art: art })].wort + " gelöscht"); offen = null;
      if (location.hash === "#einsatz") { try { history.back(); return; } catch (err) {} }
      zurUebersicht(art);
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
    return api("GET", "/api/ich").then(angemeldetAls, function (err) {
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
