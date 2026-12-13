// Lecture des phrases MP3 l'une après l'autre ; « couper » vide la file tout de suite.
export class Lecteur {
  private ctx: AudioContext;
  private file: Promise<void> = Promise.resolve();
  private sources = new Set<AudioBufferSourceNode>();
  private generation = 0;

  constructor(ctx: AudioContext) {
    this.ctx = ctx;
  }

  jouer(donnees: ArrayBuffer) {
    const gen = this.generation;
    const decode = this.ctx.decodeAudioData(donnees.slice(0));
    this.file = this.file.then(async () => {
      const buffer = await decode.catch(() => null);
      if (!buffer || gen !== this.generation) return;
      await new Promise<void>((fin) => {
        const s = this.ctx.createBufferSource();
        s.buffer = buffer;
        s.connect(this.ctx.destination);
        s.onended = () => {
          this.sources.delete(s);
          fin();
        };
        this.sources.add(s);
        s.start();
      });
    });
  }

  couper() {
    this.generation++;
    this.sources.forEach((s) => s.stop());
    this.sources.clear();
    this.file = Promise.resolve();
  }
}
