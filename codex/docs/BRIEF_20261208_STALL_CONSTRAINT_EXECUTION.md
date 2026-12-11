# Brief d'exécution — contrainte de séparation compatible avec l'adjoint

**Addendum Cf-margin / H :** le
[brief complémentaire](BRIEF_20261208_CF_MARGIN_AND_OFFLINE_H.md) définit
les options C++, la reconstruction primal/AD et le pilote proposés par
l'utilisateur. Il remplace la restriction « pas de rebuild » pour ce lot,
en conservant les défauts et le capteur historique comme témoin. Préparation
seule à ce stade ; aucune mise en œuvre du nouvel indicateur n'est déclarée.
Ce lot peut commencer sans attendre 14,1° ; calibration finale après examen +2.

**État après reprise « computation done » du 8 décembre :** S01 analysée ;
reconstruction scalaire/champ vérifiée sur un état compressible et un état
incompressible. L'extracteur a été corrigé pour conserver la densité exacte
enregistrée (accord 1,19e-13, sans nouvelle CFD ni tolérance relâchée).
Trois contrôles NLR +2 sont disponibles. Mise à jour ultérieure : 14,1°
a été relancé depuis 1790 sur demande explicite ; voir le handoff pour le
suivi. La capture unique à 10,5° est achevée, analyse encore à faire.
S03 n'a pas encore produit de seuils ; S04–S06 restent à exécuter. Bilan dans
[`STALL_FIELD_AUDIT_20261208.md`](../studies/cfd_validity/STALL_FIELD_AUDIT_20261208.md).

## Mandat et résultat attendu

Le 8 décembre 2026, l'utilisateur a demandé de préparer ce brief et de lancer
le travail discuté dans `PROPOSAL_20261208_STALL_CONSTRAINT.md`. Le travail
autorisé comprend la reclassification, l'audit hors ligne, l'implémentation
d'un scénario de garde, sa vérification CFD bornée et la calibration.
**Aucune optimisation de profils n'est lancée par ce mandat.** La préparation
et les diagnostics ne valent pas validation du gradient de CL.

Résultat attendu : une contrainte par élément dont le gradient est qualifié
près de sa limite, avec une calibration documentée du risque de décrochage,
une règle reproductible d'échec du point de garde et des limites de validité
explicites. Une conclusion négative, étayée et accompagnée du prochain test
utile est un résultat valide de la campagne.

Lire `AGENTS.md`, `HANDOFF.md`, `FINDINGS_AND_DECISIONS.md`, `MIGRATION.md`,
le brief historique et sa revue du 8 décembre. Le présent brief régit cette
campagne ; les résultats historiques ne sont pas requalifiés implicitement.

## Périmètre et invariants

- jony3 uniquement pour les calculs ; ne pas utiliser jony1 pour cette campagne.
  Préserver `wingopt-mantle-cfd-20261206` et la file `codex-nlr7301` existants.
- Orchestra/HTCondor reste désactivé. Lancement direct détaché et journalisé.
- Pas de push, pas de modification du projet multifoil ou de `studies/mesh_study`.
- Conserver l'indicateur C++ actuel, son échelle et son masque comme témoin.
  Pour le lot Cf-margin, le rebuild optionnel suit les gates du brief
  complémentaire ; les défauts de production restent inchangés.
- Diagnostics : DASimpleFoam incompressible, SA Fv3, convection de référence
  `bounded Gauss linearUpwindV grad(U)`, FFD séparé, rotations IDWarp désactivées.
- Mantle +1 ±100 m est le modèle diagnostique étudié. Snappy reste la référence
  de validation du projet. Les comparaisons Mantle +2 sont des contrôles de
  sensibilité distincts, pas une déclaration de convergence en maillage.
- Préserver la référence analytique de fairness et les limites cumulatives.
  Les pilotes historiques qui enregistrent `profile_fairness_reference_dir=cad`
  ne constituent pas une autorisation de rebaser cette référence.
- Chaque résultat conserve géométrie, maillage, modèle, schéma, initialisation,
  arrêt, rangs et version. Les checkpoints compressibles ne servent pas de
  champs initiaux incompressibles.
- Pas de reprise depuis les champs générés de la racine après échec.

## Sources et acquisition

| Source | Emplacement sur jony3 | Usage |
|---|---|---|
| Pilotes, D, C, R, S | `/home/jony/dafoamRuns/codex_pilot_20261205T102947Z` | JSON de dérivées, conditions et logs |
| NLR7301 | `/home/jony/dafoamRuns/codex_nlr7301_20261207T205116Z` | Champs pariétaux, statut, Cp ; comparaison externe |
| Étude CFD antérieure | `/home/jony/dafoamRuns/codex_cfd_validity_20261202T150820Z` | Champs existants et contrôles historiques |
| Référence expérimentale | `studies/cfd_validity/nlr7301/data` | Source, licence et empreintes déjà documentées |

La collecte lit les sources sans les modifier. Chaque fichier acquis porte
chemin source, taille et SHA-256 ; une source modifiée pendant la lecture est
refusée. Les sorties volumineuses restent sous `studies/cfd_validity/results/`
(ignoré par Git) ou dans un nouveau répertoire de campagne sur jony3.
Ne pas analyser un cas encore actif comme un résultat final.

## Étapes, livrables et points d'arrêt

### S01 — Inventaire et reclassification de l'existant

1. Collecter tous les JSON de pilotes et leurs métadonnées ; inventorier
   également les échecs et les directions sans adjoint.
2. Distinguer quatre pas main10 (3/1,5/0,75/0,375 mm), trois pas AOA
   (0,2/0,1/0,05°) et la rotation à un seul pas (0,25°).
3. Réutiliser les formules de `post/topology/derivatives.py` : bruit,
   troncature `(4/3)|D(h)-D(h/2)|`, k=2, plafond 5 %, signal significatif et
   Taylor résolu d'ordre 1,5–2,5. Ne pas traiter deux pas non consécutifs
   comme une paire h/h2. Le plus petit pas ne vérifie pas à lui seul.
4. Conserver les priors du contrat cité dans un résultat conservateur ; un
   calcul avec le bruit mesuré seul est un diagnostic séparé, pas un
   changement silencieux de politique. Le contrat T07 complet est lié à une
   autre référence : son application numérique aux pilotes ne certifie pas
   la provenance ni les répétitions absentes.
5. Pour fusionner C2/C4, contrôler les réglages, CAD/FFD, les bases et les
   états auxquels les adjoints ont été évalués. Rapporter séparément les
   résultats avec chaque adjoint ; ne pas recentrer les sorties pour améliorer
   artificiellement le Taylor. Les branches et chemins insuffisamment
   documentés restent des limites explicites.
6. Produire JSON détaillé, tableau lisible et corrections du brief historique
   et de `CONCLUSIONS.md`. Les observations brutes restent disponibles.

**Sortie :** statut par réponse/direction/incidence, preuves manquantes et
liste minimale des calculs supplémentaires. Un échec de CL ne bloque pas
l'audit du capteur, mais bloque toute déclaration d'objectif validé.

### S02 — Audit pariétal hors ligne

1. Inventorier les champs réellement conservés : vecteur wallShearStress,
   géométrie correspondant au temps, état physique et statut du calcul.
   Les min/max et les champs initiaux ne remplacent pas une solution.
2. Recalculer le capteur actuel : signe, unités cinématiques/dynamiques,
   projection sur l'écoulement libre, masque d'extrados, aires, normalisation,
   beta=10 et tauRef=1 Pa avec conversion incompressible.
3. Retrouver la valeur scalaire d'un état DAFoam connu avant de considérer
   l'extracteur comme équivalent à la fonction de production. Si cette
   preuve manque, les cartes restent des diagnostics non certifiés.
4. Exporter une ligne par face : position, normale, aire, cisaillement,
   projection, poids, contribution au capteur et indicateur de zone sensible.
5. Examiner les contributions près du bord d'attaque, de la fente et du
   bord de fuite. Une comparaison tangentielle hors ligne ne change pas le
   capteur de production et doit conserver sa propre définition.
6. Les cas oscillants sont explicitement des instantanés ; ne pas confondre
   le capteur d'un champ moyen avec la moyenne du capteur non linéaire.

**Arrêt ciblé :** fichiers manquants, format non pris en charge ou absence
de correspondance état/maillage. Conserver les autres résultats. Si une
capture CFD supplémentaire est nécessaire, en définir une seule d'abord,
avec sauvegarde des champs et capteur au même état, avant tout balayage.

### S03 — Calibration préliminaire et choix des états de test

Comparer séparation calculée et évolution CL sur les polaires et géométries
existantes. Proposer des plafonds distincts principal/volet, sans adopter
automatiquement 0,05–0,06. Distinguer les familles de modèles et maillages.

NLR7301 contrôle le biais de prédiction : ne pas relever le seuil pour faire
accepter une CFD séparée lorsque l'expérience reste attachée. Réserver des
géométries entières à la validation finale ; les incidences d'une même
géométrie ne constituent pas des géométries indépendantes.

**Point d'arrêt scientifique :** si les états acceptables et décrochés ne
peuvent pas être séparés par les deux capteurs, documenter le contre-exemple
et proposer la modification minimale (zone, observable ou modèle). Pas de
campagne exhaustive sur une contrainte déjà inadéquate.

### S04 — Scénario de garde et petit pilote

Implémenter un scénario distinct `stall_guard` à `alpha + delta_alpha`.
La première valeur candidate est 0,5° ; 1° reste un essai de sensibilité.
La valeur reste fixe dans une campagne. Les plafonds doivent être fournis
explicitement par la calibration ; aucun défaut numérique ne les invente.

- Découpler création du scénario et activation de `stall_margin`.
- Contraindre `mainSeparation` et `flapSeparation` au nominal et à la garde,
  sans différence de CL dans les nouvelles contraintes.
- Préserver les modes existants derrière des options explicites, par défaut
  inchangées tant que la nouvelle configuration n'est pas qualifiée.
- Vérifier géométrie commune, dérivée d'alpha_guard par rapport à alpha,
  contexte solveur propre à chaque scénario et absence de collision des
  écritures de champs.
- Tester l'échec, la récupération et le retour au dernier état accepté.

| Statut | Interprétation et action |
|---|---|
| État qualifié, séparation sous les limites | Admissible selon ce contrôle |
| État qualifié, séparation excessive | Contrainte violée, valeur et gradient utilisables si vérifiés |
| État non résolu dans le budget | Évaluation échouée ; rejet du pas, aucun gradient fabriqué |
| Erreur d'infrastructure | Arrêt/reprise documentée, aucune étiquette physique |

La convergence CL-only reste un label séparé. Pour les diagnostics de
gradient, utiliser l'arrêt résiduel, d'abord 1e-10 comme C2/C4, avec cap
diagnostique explicite de 24 000 itérations. L'adjoint n'est pas exécuté sur
un état non qualifié. Ce choix ne modifie pas les défauts de production.
Une reprise bornée éventuelle est pré-enregistrée avec le même protocole de
branche ; pas de recherche opportuniste d'une solution acceptable.

**Pilote :** base et petit nombre de directions déjà documentées, aux deux
incidences, avant extension. En cas d'échec systématique de la garde ou du
gradient, arrêter et analyser ; ne pas réduire delta_alpha en cours de route.

### S05 — Vérification étendue

Couvrir chaque famille de DVs : mainShape, flapShape, AOA, flapRotation,
flapTranslation x/y, puis des directions combinées. Le plan distingue
« familles couvertes » et « tous les composants vérifiés ».
Tester des états proches des seuils candidats. Échelles de pas adaptées au
signal, domaines de confiance et unités physiques, congelées avant lancement.

Chaque évaluation conserve les champs utiles au diagnostic et les états
primaux/adjoints, sans remesher au milieu d'une paire. Appliquer le contrat
complet ; les faibles signaux non résolus ne deviennent pas des succès.
Les règles d'arrêt empêchent de poursuivre une phase coûteuse après un
désaccord net systématique.

**Budget avant lancement :** environ `2 signes × n_pas × n_directions ×
2 incidences` résolutions primales, plus bases, répétitions et adjoints.
Mesurer le petit pilote pour estimer temps et mémoire ; « une journée »
n'est pas un budget validé. Le nombre de seconds membres adjoints est lié
aux réponses contrôlées et doit être compté séparément.

### S06 — Validation des seuils et décision

Sur les géométries réservées, contrôler faux négatifs, faux positifs, perte
de portance imposée par la réserve d'incidence, sensibilité +2 et validation
de référence snappy. Rapporter l'effectif et l'incertitude ; zéro faux
négatif sur peu de cas ne prouve pas une garantie universelle.

La décision finale distingue : capteur/gradient qualifié, pertinence physique
dans le domaine testé, objectif CL qualifié, seed incompressible admissible,
et aptitude à lancer un pilote d'optimisation. Aucun de ces statuts ne se
substitue aux autres.

## Exécution, reprise et preuve

- Petites analyses interactives ; toute campagne longue utilise un script
  autonome, un répertoire neuf et des sorties atomiques incrémentales.
- Sur jony3, démarrer au plus un nouveau flux CFD de 8 rangs après préflight.
  Respecter les planchers disque/inodes/mémoire de `migration/hosts.json`,
  le plafond mémoire et l'absence de swap du conteneur. Les ressources déjà
  occupées ne sont pas libérées en arrêtant les autres projets.
- Après lancement long : confirmer le démarrage, enregistrer commande,
  image/source, résultats attendus et commande de statut, puis rendre la main.
- Une reprise saute uniquement les sorties dont les entrées et empreintes
  correspondent. Un fichier `result.json` seul ne prouve pas la réussite.
- Les tests unitaires couvrent classification, extraction, cas incomplets,
  scénario et récupération. Exécuter `migration/check_project.sh` pour les
  changements de code entrant dans le projet ; ajouter les vérifications
  explicites des scripts d'étude que ce script ne couvre pas.

## État de démarrage

Le manifeste historique a passé la vérification des 2 334 fichiers.
Préflight initial jony3 : environ 60 GB de disque libre et 97 GB de mémoire
disponible ; charge environ 40 sur 64 processeurs logiques, deux conteneurs
scientifiques actifs. Ces valeurs doivent être recontrôlées avant CFD.

S01 est démarrée par `studies/cfd_validity/collect_stall_evidence.py`.
Le statut et les résultats de cette session seront ajoutés ici avant passage
de relais. L'autorisation des étapes suivantes persiste, sous réserve de
leurs points d'arrêt scientifiques et du budget explicite.

## Résultats de la première session et commandes de reprise

S01 : **analyse effectuée**, 20 cas et 170 fichiers collectés avec empreintes,
40 comparaisons reclassifiées. Le tableau durable est
`studies/cfd_validity/STALL_RECLASSIFICATION_20261208.md` ; JSON détaillé,
sources et journaux sont sous `studies/cfd_validity/results/stall_20261208/`.
Le brief historique et `CONCLUSIONS.md` ont été corrigés. Les scripts anciens
affichent désormais un avertissement indiquant leur portée diagnostique.

La fusion C2/C4 est compatible sur les paramètres physiques et les empreintes
CAD/FFD/dictionnaires collectés. Le changement de `runScript.py` ajoute les
totaux CD ; le pilote initial diffère par le correctif de renommage des
solutions. Ces versions restent distinguées. Les preuves de bruit et de
chemins du contrat T07 demeurent incomplètes ; les nouveaux labels ne
certifient pas une nouvelle campagne indépendante.

S02 : extracteur testé sur un vrai champ NLR7301 à 10°, par face, sans
résolution CFD. Convention de signe vérifiée dans la source OpenFOAM v2506
de l'image active : `wallShearStress=(-Sf/magSf)&Reff`, opposée à la traction
utilisée par notre fonction DAFoam. Le calcul offline est encore
`equivalence=not_demonstrated` : il ne faut pas déduire un seuil de ce seul essai.
L'extracteur conserve les statuts des champs non accessibles/non pris en
charge ; il ne substitue pas silencieusement les champs initiaux.

Tests : 12 tests ciblés passent ; 39 tests du module de dérivées passent avec
un skip. Les contrôles globaux s'arrêtent sur trois erreurs dues à des fixtures
FFD manquantes/incohérentes, sans changement de ces fichiers dans cette session.
Le manifeste historique vérifie 2 334 fichiers. Détails dans `project_checks.log`,
`targeted_tests.log` et `classifier_tests.log` du répertoire de résultats.

Reproduire la reclassification locale (depuis `codex/`) :

```bash
python3 studies/cfd_validity/reclassify_stall_derivatives.py \
  --evidence studies/cfd_validity/results/stall_20261208/evidence \
  --output studies/cfd_validity/results/stall_20261208/analysis
```

Lancement S02 autonome, sans CFD, avec un CPU et 2 GiB de mémoire maximum :

```bash
python3 studies/cfd_validity/launch_stall_field_audit.py
```

Ne pas relancer si l'audit est actif. Le fichier
`studies/cfd_validity/results/stall_20261208/field_audit_launch.json` contient
l'unité systemd exacte, son empreinte source et la commande de statut.
Le script ne réactive aucun service Orchestra.

```bash
ssh jony3 'cat /home/jony/dafoamRuns/codex_stall_audit_20261208/audit/status.json'
ssh jony3 'tail -30 /home/jony/dafoamRuns/codex_stall_audit_20261208/logs/audit.log'
```

Après la fin, récupérer l'audit et examiner les cartes/tableaux par face ainsi
que les cas exclus avant S03. Le fichier `.lock` n'est retiré manuellement
qu'après confirmation que l'unité précédente est arrêtée (interruption forcée).
Une reprise recalcule les résultats à partir des entrées présentes et produit
de nouvelles empreintes, sans utiliser un résultat ancien comme certificat.

S03–S06 restent à exécuter. Le scénario de garde n'est pas encore implémenté ;
aucune nouvelle CFD ni optimisation n'a été exécutée dans S01/S02.

**Lancement confirmé le 8 décembre à 10 h 07 (Europe/Paris).** Unité
`codex-stall-fields-20261208T090717Z.service`, active/running au contrôle de
démarrage ; 35 cas inventoriés et 13 états extraits à cet instant.
Script SHA-256 : `a6d067f8bcc0978e72e98232b58dfba809dae6fb4f76c1cda8fcac59a6ba9ccc`.
Ce compteur initial n'est pas un bilan final. Le job ne démarre pas S03–S06.

## Bilan S02 après reprise et expérience suivante

Le bilan remplace le compteur de lancement ci-dessus : **138 cas, 27 états
extraits, aucun échec d'extraction** ; 106 cas sans champ pariétal de solution,
3 cas inachevés exclus, 2 incidences manquantes. Les 193 fichiers transférés
(8 535 030 octets) sont vérifiés par SHA-256. Résultats, carte de couverture,
tableau complet et figure :
[`STALL_FIELD_AUDIT_20261208.md`](../studies/cfd_validity/STALL_FIELD_AUDIT_20261208.md).

Une copie isolée de l'état compressible `yp_mantle_a13/6762` permet de
recalculer wallShearStress par post-traitement natif, sans CFD. Les scalaires
principal/volet reproduisent les valeurs DAFoam à respectivement 2,93e-12 et
1,00e-11 près. La comparaison valide la reconstruction sur cet état seulement.
À cette étape historique, le capteur courant était conservé sans rebuild
C++ ; le lot optionnel Cf-margin est désormais défini par l'addendum. Les premiers 5 % de
l'étendue x expliquent presque tout l'écart de projection à 10° sur NLR7301.

S03 reste partielle : le saut observé entre 13,1° et 14,1° ne détermine pas
un plafond unique, les labels source ne qualifient pas un gradient et les
champs de la polaire codex incompressible manquent. Aucune valeur 0,05–0,06
n'est promue, aucun taux de faux négatifs n'est revendiqué.

La capture supplémentaire unique prévue par S02 est maintenant concrète :

- jony3, image exacte déjà installée, 8 rangs / 16 GiB / aucun swap ;
- géométrie CAD/FFD de C2, maillage d'origine `m_d100_p1`, champs uniformes
  incompressibles, α=10°, SA-Fv3/linearUpwindV, rotations IDWarp désactivées ;
- `run_primary` seul, arrêt résiduel 1e-10, cap 24 000, timeout primal 4 h ;
- conservation des champs décomposés et reconstruits, scalaires et logs ;
- post-traitement natif sur une copie séparée, comparaison avec tolérance
  `max(1e-8,1e-6*abs(S_DAFoam))`, sans modification des champs DAFoam ;
- référence `reference/analytic_cad` conservée pour la fairness ;
- arrêt sur échec de convergence ou d'équivalence ; ni adjoint ni optimisation.

```bash
python3 studies/cfd_validity/launch_stall_capture.py
```

Le lanceur refuse une seconde exécution si `results/stall_20261208/capture_launch.json`
existe. Ce fichier identifie le conteneur, le répertoire, les paramètres et
les empreintes. Dans ce répertoire distant : `status.json`, `capture.log`,
`case/logs/run_primary.log`, `primal_qualification.json`, `comparison.json`.
`completed` signifie que la capture et la comparaison ont réussi, pas que
la CFD physique ou l'adjoint sont qualifiés. Les sources ne sont jamais modifiées.

Reprise après échec : consulter le code de sortie et les logs d'abord. Si
`primal.ok` existe et seule l'étape suivante a échoué, une reprise avec
`docker start <conteneur>` saute le primal. Une copie native partielle exige
inspection avant reprise. Si le primal a échoué, conserver l'essai, archiver
le fichier local de lancement et préparer un nouvel essai depuis les mêmes
champs uniformes ; ne pas relancer silencieusement les champs en échec.

Vérifications de cette reprise : 16 tests diagnostiques passent ; syntaxe
Python, préparation distante et shell vérifiées ; `git diff --check` passe ;
manifeste historique de 2 334 fichiers à nouveau vérifié. Les tests globaux
avec fixtures FFD manquantes n'ont pas été relancés. Le scénario de garde
reste à implémenter après la capture et le choix justifié des états de test.

**Lancement confirmé le 8 décembre à 10 h 37 (Paris)** : conteneur
`codex-stall-capture-20261208t093615z`, répertoire
`/home/jony/dafoamRuns/codex_stall_capture_20261208T093615Z/`, étape `primal`.
Les conteneurs wingopt et NLR7301 sont toujours actifs. Une erreur de
chargement de l'environnement fournisseur sous `set -e` a été corrigée
avant toute CFD ; l'incident et les empreintes des scripts sont conservés
dans `launch.json`. Ne pas confondre ce lancement avec un résultat achevé.

```bash
ssh jony3 'cat /home/jony/dafoamRuns/codex_stall_capture_20261208T093615Z/status.json'
ssh jony3 'tail -25 /home/jony/dafoamRuns/codex_stall_capture_20261208T093615Z/case/logs/run_primary.log'
ssh jony3 'docker inspect codex-stall-capture-20261208t093615z --format "{{json .State}}"'
```

## Reprise après la fin des calculs — capture et contrôle +2

La capture 10° ci-dessus est terminée : arrêt à 8102, CL=3,147266020226,
résidu minimal 9,99098e-11. Le code de sortie 1 venait du contrôle final
scalaire/champ, sensible à l'arrondi rho=1,22523 utilisé par l'extracteur.
La version 2 reprend rho=1,2252256827617731 depuis le résultat DAFoam et
retrouve les deux scalaires à 1,19e-13 près, sans changer les tolérances.
Les champs d'origine n'ont pas été modifiés et aucune CFD n'a été relancée
pour cette correction. Données figées : `capture_frozen/` (580 fichiers,
29 685 289 octets vérifiés), sous `results/stall_20261208/`.

NLR +2 à 6/10/13,1° est analysé. Le point 14,1° reste arrêté sur demande.
Le signal 9 envoyé au superviseur du cas arrêté a aussi fait terminer la
file xargs après les deux cas actifs : les quatre LUST prévus ne sont pas
partis. Les scripts restent limités à deux slots de huit rangs ; cette
reprise n'en lance aucun. L'échec du post-traitement Cp est conservé dans
les résultats sources, indépendamment de leur label de stabilité CL.

Prochaine expérience minimale, avant de fixer un plafond : **10,5° depuis
le même départ uniforme que 10°**, pour évaluer la convergence et la valeur
de séparation au point de garde +0,5°. Les seuls paramètres modifiés sont
l'incidence et les outils d'extraction corrigés. Un seul slot MPI-8,
16 GiB sans swap, cap 24 000 / cible 1e-10 / timeout primal 4 h. Le run_primary
mono-scénario ne vaut pas implémentation du futur scénario `stall_guard`.

```bash
python3 studies/cfd_validity/launch_stall_capture.py --aoa 10.5 \
  --record studies/cfd_validity/results/stall_20261208/capture_10p5_launch.json
```

Le fichier de lancement est distinct et le lanceur refuse de l'écraser.
19 tests diagnostiques passent ; manifeste historique, scripts Python/shell,
préparation distante et `git diff --check` vérifiés. Les autres résultats
et limites de qualification du brief demeurent applicables.

**Lancement 10,5° confirmé le 8 décembre à 14 h 34 (Paris)** : conteneur
`codex-stall-capture-20261208t133421z`, un slot de huit rangs. Suivi :

```bash
ssh jony3 'cat /home/jony/dafoamRuns/codex_stall_capture_20261208T133421Z/status.json'
ssh jony3 'tail -25 /home/jony/dafoamRuns/codex_stall_capture_20261208T133421Z/case/logs/run_primary.log'
```

À sa fin, vérifier `comparison.json` et les preuves de convergence avant
de choisir les plafonds provisoires et d'intégrer `stall_guard`. Ce calcul
n'est pas un balayage ; il n'enchaîne aucun autre angle automatiquement.
