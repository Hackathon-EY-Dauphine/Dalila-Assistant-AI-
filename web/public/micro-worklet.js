// Capte le micro et renvoie du PCM 16 bits, 16 kHz, mono, par paquets de 20 ms.
// Phone.tsx ouvre le micro dans un contexte à 16 kHz : le navigateur rééchantillonne
// alors proprement et ratio vaut 1. Sinon (Firefox), on rééchantillonne ici en faisant la
// MOYENNE des échantillons couverts par chaque sortie : un filtre passe-bas simple.
class MicroPCM extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / 16000;
    this.position = 0;
    this.somme = 0;
    this.compte = 0;
    this.tampon = new Int16Array(320); // 20 ms à 16 kHz
    this.n = 0;
  }

  process(entrees) {
    const canal = entrees[0] && entrees[0][0];
    if (!canal) return true;
    for (let k = 0; k < canal.length; k++) {
      this.somme += canal[k];
      this.compte++;
      this.position += 1;
      if (this.position >= this.ratio) {
        const v = this.somme / this.compte;
        this.tampon[this.n++] = Math.max(-32768, Math.min(32767, Math.round(v * 32767)));
        if (this.n === this.tampon.length) {
          this.port.postMessage(this.tampon.buffer.slice(0));
          this.n = 0;
        }
        this.somme = 0;
        this.compte = 0;
        this.position -= this.ratio;
      }
    }
    return true;
  }
}

registerProcessor("micro-pcm", MicroPCM);
