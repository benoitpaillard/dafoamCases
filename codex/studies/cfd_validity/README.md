# Validité CFD de `codex` : domaine, maillage, instationnaire

> Bilan : voir [CONCLUSIONS.md](CONCLUSIONS.md) (4 décembre 2026).

Étude lancée le 2 décembre 2026 pour vérifier sur `codex` les points de
`multiProfile_successiveTargets/cfd_validity_check/CONCLUSIONS.md`. Géométrie
fixe : référence du 5 octobre (`handoff_20261009`, CL 3,3946931488 à
14,82286°, 17 096 cellules). Aucune optimisation et aucune modification de la
référence.

## Ce que chaque phase mesure

| Phase | Cas | Question |
|---|---|---|
| 0 — gate | `g0_bundle` : modèle de production (`runScript.py -task run_model`) sur l'état exact du 5 octobre | L'outillage reproduit-il CL et la marge ? Seuils : \|ΔCL\| ≤ 1e-4, \|Δmarge\| ≤ 2e-3. En cas d'échec, l'étude s'arrête. |
| 0b | `orig_o0` → `g1_orig_remesh` | Le maillage régénéré est-il identique au maillage de référence ? Le CL est-il le même ? |
| 1 — domaine | `dom_d25/50/100/200` : ±L m, bloc intérieur de référence identique (−8..12 × −6..6, mailles de 0,25 m) entouré de blocs à progression géométrique | Variation de CL, CD et marge avec L ; ajustement Q = Q∞ + k/L. |
| 2 — maillage | `ref_orig_m1/p1`, `ref_d100_m1/p1` : décalages snappy −1/+1 (`mesh/snappy_refinement.py`) | CL, marge et décollement sont-ils convergés en maillage ? Le volet n'est pas auto-semblable (constat 22) : pas de Richardson. |
| 3 — polaire | `pol_{orig,d100}_a{11,13,17,19}`, chacun avec sa sonde à α−1 | Où sont CLmax et le décrochage dans chaque domaine ? |
| 4 — solveur natif | `nat_orig_io`, `nat_orig_fs` (frontière `freestream`), `nat_d100_io`, puis `uns_d100_p1` (rhoPimpleFoam, 0,4 s ≈ 20 temps convectifs) | Une condition de frontière corrigée suffit-elle ? La solution stationnaire existe-t-elle en instationnaire ? |
| 5 — au mieux | `ref_d100_p2` : décalage +2 | Raffinement supplémentaire ; l'étape 3-D de snappy peut échouer. |

Réglages communs des cas DAFoam : `DARhoSimpleFoam`, SpalartAllmarasFv3, image
exacte `9ad739b9`, 16 rangs, arrêt sur résidu (`PRIMAL_STOP_POLICY=residual`),
plafond diagnostique de 8 000 itérations, champs du 5 octobre projetés par
`mapFields` comme initialisation. Les CL sont rapportés à 0,1 m² comme en
production.

Le solveur natif (phase 4) utilise le SpalartAllmaras standard d'OpenFOAM v2506,
parce que SpalartAllmarasFv3 n'existe que dans DAFoam. Ses résultats se
comparent entre eux, pas directement à la référence DAFoam : `nat_orig_io`
donne l'écart dû au modèle.

## Limites connues d'avance

- Une seule géométrie, à incidence imposée.
- Le décalage +1 ne divise la maille que par 2 ; dans `successiveTargets`, le
  décollement n'apparaissait clairement qu'à ÷4. D'où la phase 5, sans garantie.
- Les domaines agrandis gardent le même bloc intérieur ; l'identité du maillage
  proche paroi est contrôlée par le nombre de faces de paroi (main/flap), pas
  cellule par cellule.

## Lancer, suivre, récupérer

```bash
./launch_jony3.sh        # instantané des sources + graine du 5 octobre → jony3, conteneur détaché
./status.sh              # état, fin du journal, tableau des résultats
./status.sh --fetch      # copie les résultats compacts dans results/ (non versionné)
```

Sur jony3 : `/home/jony/dafoamRuns/codex_cfd_validity_<horodatage>/`
(`logs/driver.log`, `results.csv`, `results.json`, `cases/<cas>/result.json`).
`launch_record.json` donne le chemin exact du dernier lancement.
