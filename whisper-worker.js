// Einsatz-Diktat – Whisper-Spracherkennung im Browser (läuft komplett auf dem Gerät).
// Das Modell wird einmalig von Hugging Face geladen und im Browser-Cache gespeichert.
// Es werden KEINE Audiodaten an einen Server gesendet.
import { pipeline, env } from "https://cdn.jsdelivr.net/npm/@huggingface/transformers@3";

// Eigene Modelle (z. B. das deutsche Whisper-Modell) liegen im Ordner models/ dieses Repos.
// Nicht vorhandene Modelle werden automatisch von Hugging Face geladen.
env.allowLocalModels = true;
env.allowRemoteModels = true;
env.localModelPath = new URL("./models/", self.location.href).href;
env.useBrowserCache = true;

let erkenner = null;
let geladenesModell = null;
let ladeVersprechen = null;

function laden(modell, dtype, schluessel) {
  const k = modell + "|" + (dtype || "q8");
  if (erkenner && geladenesModell === k) return Promise.resolve(erkenner);
  if (ladeVersprechen && geladenesModell === k) return ladeVersprechen;
  geladenesModell = k;
  erkenner = null;
  ladeVersprechen = pipeline("automatic-speech-recognition", modell, {
    dtype: dtype || "q8",
    device: "wasm",
    progress_callback: (p) => self.postMessage({ typ: "fortschritt", p }),
  }).then((pipe) => {
    erkenner = pipe;
    ladeVersprechen = null;
    self.postMessage({ typ: "bereit", modell, schluessel });
    return pipe;
  }).catch((err) => {
    ladeVersprechen = null;
    geladenesModell = null;
    throw err;
  });
  return ladeVersprechen;
}

self.onmessage = async (e) => {
  const { typ, id, modell, schluessel, dtype, audio } = e.data || {};
  try {
    if (typ === "laden") {
      await laden(modell, dtype, schluessel);
    } else if (typ === "umwandeln") {
      const pipe = await laden(modell, dtype, schluessel);
      const start = performance.now();
      const ergebnis = await pipe(audio, {
        language: "german",
        task: "transcribe",
        chunk_length_s: 30,
        stride_length_s: 5,
      });
      const text = Array.isArray(ergebnis) ? ergebnis.map((r) => r.text).join(" ") : ergebnis.text;
      self.postMessage({ typ: "ergebnis", id, text: (text || "").trim(), dauer: Math.round(performance.now() - start) });
    }
  } catch (err) {
    self.postMessage({ typ: "fehler", id, meldung: String((err && err.message) || err) });
  }
};
