// Capte le micro et renvoie du PCM 16 bits, 16 kHz, mono, par paquets de 20 ms.
// Le navigateur enregistre souvent à 44,1 ou 48 kHz : on rééchantillonne ici.
class MicroPCM extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / 16000;
    this.position = 0;
    this.tampon = new Int16Array(320); // 20 ms à 16 kHz
    this.n = 0;
  }

  process(entrees) {
    const canal = entrees[0] && entrees[0][0];
    if (!canal) return true;
    // Interpolation linéaire vers 16 kHz.
    while (this.position < canal.length - 1) {
      const i = Math.floor(this.position);
      const f = this.position - i;
      const v = canal[i] * (1 - f) + canal[i + 1] * f;
      this.tampon[this.n++] = Math.max(-32768, Math.min(32767, Math.round(v * 32767)));
      if (this.n === this.tampon.length) {
        this.port.postMessage(this.tampon.buffer.slice(0));
        this.n = 0;
      }
      this.position += this.ratio;
    }
    this.position -= canal.length;
    return true;
  }
}

registerProcessor("micro-pcm", MicroPCM);
