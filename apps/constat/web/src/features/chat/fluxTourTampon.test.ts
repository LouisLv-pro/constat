import { describe, expect, it } from "vitest";
import { creerTamponTexte } from "./fluxTour";

// Spec 83, critère 5 (rythme réel du flux) : DeepSeek envoie un petit morceau toutes les ~10 ms,
// plus souvent que les images (16 ms). Le tampon doit garder un retard court, pas le laisser
// grossir puis tout montrer d'un coup à la fin.

describe("creerTamponTexte au rythme du flux", () => {
  // Bug attrapé : chaque morceau remet l'horloge du tampon à zéro ; le temps écoulé depuis la
  // dernière image est perdu et le retard grossit tout au long de la réponse.
  it("garde un retard court quand les morceaux arrivent plus vite que les images", () => {
    const tampon = creerTamponTexte();
    let recu = "";
    let prochaineImage = 0;
    let retardMax = 0;
    for (let t = 0; t <= 2_000; t += 10) {
      recu += "abc";
      tampon.recevoir(recu, t);
      while (prochaineImage <= t) {
        const montre = tampon.avancer(prochaineImage);
        if (prochaineImage > 300) retardMax = Math.max(retardMax, recu.length - montre.length);
        prochaineImage += 16;
      }
    }
    expect(retardMax).toBeLessThan(150);
  });

  // Bug attrapé : après une pause du flux, le bloc suivant sort d'un coup à la première image
  // (temps de la pause compté comme temps d'écriture).
  it("ne montre pas d'un coup un bloc arrivé après une pause", () => {
    const tampon = creerTamponTexte();
    tampon.recevoir("Début. ", 0);
    for (let t = 16; t <= 496; t += 16) tampon.avancer(t);
    const recu = "Début. " + "abcdefghij".repeat(200);
    tampon.recevoir(recu, 1_000);
    expect(tampon.avancer(1_016).length).toBeLessThan(recu.length / 2);
  });
});
