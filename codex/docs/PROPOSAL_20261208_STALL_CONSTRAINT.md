# Proposition : contrainte de séparation pour l'optimisation high lift

8 décembre 2026. Proposition issue de la revue
`REVIEW_20261208_CL_GRADIENT_AND_SCHEMES.md` et de la lecture du code de
`DAFunctionWallShearStressSoftplus`. Ce document ne change aucune politique,
ne valide aucun seuil et n'autorise aucun lancement d'optimisation.

## Recommandation

Employer des indicateurs lissés de séparation, distincts pour le principal et
le volet, comme contraintes différentiables. Les contrôler au point optimisé
et à une incidence légèrement supérieure. Vérifier indépendamment la polaire
et le comportement à proximité du maximum de portance pour les candidats
retenus. Le capteur est un substitut à calibrer, pas une preuve universelle
de non-décrochage.

La marge en incidence est une exigence de conception à choisir ; son choix
réduit potentiellement la portance exploitable. Maximiser CL avec une marge
strictement positive et rechercher le maximum exact sans marge sont deux
problèmes différents. Une faible séparation locale peut être admissible.

## Formulation candidate

Pour chaque élément e, utiliser une moyenne pondérée de
`sigmoid((Cf_crit - Cf_t)/epsilon)` sur son extrados, avec
`Cf_t = (tau_wall . tangent_attached)/(0.5 rho U_inf^2)`.

- `Cf_crit=0` mesure le cisaillement inversé ; un seuil positif mesure aussi
  le faible cisaillement, et doit faire l'objet d'une calibration distincte.
- `epsilon > 0` fixe une largeur de lissage finie. Le rendre presque nul
  concentrerait les sensibilités sur trop peu de faces. Tester la stabilité
  des gradients et des classements avec epsilon/2 et 2 epsilon.
- La tangente est orientée dans le sens attendu de l'écoulement attaché sur
  l'extrados, déterminée par la géométrie et non par le signe du cisaillement.
  Les zones, leur orientation et les poids doivent rester cohérents pendant
  la déformation. Les poids géométriques, les aires, les tangentes et la
  normalisation doivent être inclus dans la différentiation.
- Auditer le voisinage du bord d'attaque et du point d'arrêt : un faible
  cisaillement ou une mauvaise projection ne doit pas être interprété
  automatiquement comme une séparation dangereuse.
- Garder des contraintes distinctes par élément. Si une moyenne masque des
  séparations localisées préjudiciables, tester une contrainte par zone
  physique avec une pondération lisse ; ne pas multiplier les capteurs sans
  montrer la défaillance de la version simple.

Le code actuel calcule déjà une moyenne lissée de cisaillement inversé avec
une pondération d'extrados : `sigmoid(-beta*tau_parallel/tauRef)`.
La projection est celle de l'écoulement libre, et le masque d'extrados dépend
de la normale et de l'incidence. Conserver cette version comme témoin ; vérifier
les champs face par face avant de la remplacer. À vitesse et densité fixes,
réécrire son échelle en Cf ne change pas sa régularité.

Formulation d'optimisation proposée : maximiser `CL(x, alpha)` sous les
contraintes géométriques existantes et
`S_e(x, alpha) <= S_e,max`, `S_e(x, alpha + delta_alpha) <= S_e,max`.
Les deux seuils d'élément sont calibrés séparément. `delta_alpha` est fixé
pour une étude donnée, pas ajusté par l'optimiseur. Cette paire de points
ne garantit pas toute la polaire : la validation externe reste nécessaire.

## Implémentation envisagée

1. Réparer d'abord la classification des dérivées : incertitude de troncature,
   bruit selon le contrat, test de Taylor et traitement des signaux faibles.
2. Conserver `mainSeparation` et `flapSeparation` comme fonctions DAFoam
   différentiées. Toute variante du capteur doit exister dans les compilations
   primal et AD, avec version et paramètres enregistrés.
3. Dans `runScript.py`, découpler la création d'un scénario de contrôle de
   l'activation de `stall_margin`. Le scénario proposé utilise
   `alpha_guard = alpha + delta_alpha` et des contraintes de séparation,
   sans différence de CL dans la contrainte. Vérifier aussi la dérivée de
   cette connexion par rapport à alpha et le contexte propre à chaque scénario.
4. Préserver les contraintes de géométrie et la référence analytique de
   fairness. Ne pas modifier automatiquement les règles d'acceptation et
   de redémarrage au seul motif qu'un nouveau capteur est disponible.

## Deux validations indispensables

**Gradient.** Sur connectivité fixe, même branche et configuration réparée,
contrôler les partielles de fonction puis les dérivées totales. Couvrir
mainShape, flapShape, incidence, rotation et translations du volet, ainsi
que des directions combinées, aux deux incidences. Tester aussi des points
proches des limites actives ; un gradient presque nul loin de la limite
ne suffit pas. Appliquer le contrat complet, sans déclarer vérifié un
signal non résolu. Le seuil de 5 % du contrat ne doit pas être relâché
silencieusement.

**Pertinence physique.** Réutiliser les champs et polaires existants avant
tout nouveau calcul. Comparer les indicateurs au développement de la
séparation et à la perte de portance sur plusieurs géométries proches.
Calibrer les seuils sur une partie des géométries, puis contrôler les
faux négatifs sur les autres, avec le maillage de validation autorisé.
Vérifier la sensibilité au maillage et au traitement de paroi. Si des
écoulements acceptables et décrochés ont les mêmes valeurs des indicateurs,
un simple seuil ne suffit pas : revoir le capteur plutôt que prétendre
qu'une limite plus sévère constitue une validation.

Le plafond 0,05–0,06 n'est pas adopté : la polaire du principal à géométrie
fixe ne calibre ni le volet ni les profils déformés.

## Limites à conserver dans toute décision

Un capteur lisse ne rend pas automatiquement l'état CFD différentiable.
Pour `R(W,x)=0`, l'adjoint de S satisfait
`R_W^T psi = S_W^T`, et `dS/dx = S_x - psi^T R_x`.
La cohérence du résidu et de sa dérivée, la convergence de l'état et la
régularité de la branche restent nécessaires. À proximité d'une perte de
stabilité ou d'un saut de branche, cette représentation peut devenir
inadéquate ; le lissage de S ne corrige pas ce défaut.

Le gradient de l'objectif CL reste une question ouverte, indépendamment
du succès éventuel des contraintes. Une optimisation proche du décrochage
ne devient donc pas validée par la seule vérification de S.

## Appuis bibliographiques

- Kenway et Martins : capteur d'aire séparée lissé utilisé pour une contrainte
  de buffet. Il soutient la famille de formulation, pas le transfert de son
  seuil au cas multiélément incompressible :
  https://www.nas.nasa.gov/assets/nas/pdf/ams/2017/AMS_20170207_Kenway.pdf
- *Airfoil Separation Constraint Formulation for Aerodynamic Shape
  Optimization* : discussion des limites d'une projection sur l'écoulement
  libre au bord d'attaque et proposition d'une direction locale pour le
  capteur. La formule au cisaillement proposée ici reste une adaptation à
  vérifier, et non une reproduction validée de cet article :
  https://www.researchgate.net/publication/384397082_Airfoil_Separation_Constraint_Formulation_for_Aerodynamic_Shape_Optimization

Consultation des extraits indexés des sources primaires le 8 décembre 2026.
Les PDF NASA et Deep Blue n'ont pas été ouverts avec succès par l'outil web.
Pas de nouvelle simulation, compilation ou mesure de coût pendant cette analyse.

## Discussion critique du séquencement proposé par l'utilisateur

L'utilisateur propose de reclasser l'existant, auditer les champs, implémenter
la garde, vérifier les gradients puis calibrer les seuils. Les précisions
ci-dessous sont des recommandations ; les étapes ne sont pas lancées.

- Conserver le capteur actuel avant tout changement C++ est prioritaire.
  Une tangente locale n'est pas déclarée supérieure dans ce cas sans audit.
- Commencer l'étude de la garde à +0,5 degré est une hypothèse raisonnable ;
  +1 degré est un essai de sensibilité, pas une marge déjà validée. Fixer la
  marge pour une campagne et vérifier qu'une base admissible existe.
- Distinguer « convergé et séparation admissible », « convergé et séparation
  excessive » et « évaluation non résolue ». Le dernier statut exclut
  l'acceptation du design selon le budget et le protocole déclarés, sans
  constituer une preuve de décrochage. En optimisation, utiliser le mécanisme
  d'échec d'évaluation/rejet du pas, pas une valeur artificielle munie d'un
  gradient nul. Tester la récupération et le retour au dernier état accepté.
- La qualification adjoint exige des états et gradients suffisamment convergés.
  Le label historique CL-only reste séparé et n'est pas redéfini par cette
  exigence. Ne pas lancer un adjoint sur un état de garde non qualifié.
- Vérification des listes `pilot_point_c2.json` et `pilot_point_c4.json` :
  main10 dispose de quatre pas (3, 1,5, 0,75, 0,375 mm), l'incidence de trois
  (0,2, 0,1, 0,05 degré). `pilot_point_fdB.json` inclut déjà la rotation du
  volet à ±0,25 degré, sans échelle de pas complète. Il faut vérifier les
  résultats effectivement disponibles, pas seulement les listes prévues.
- Le nombre de pas ne suffit pas à affirmer que le contrat complet est
  vérifiable : contrôler bruit, bases, branches, provenance et disponibilité
  des répétitions. La fusion C2/C4 ne doit pas masquer les décalages de base.
- `native_dicts` demande un champ `wallShearStress`, mais il reste à inventorier
  les fichiers distants effectivement conservés. Une table min/max ne suffit
  pas. L'analyse hors ligne doit reproduire signe, unités, normales, aires,
  masque et normalisation de la fonction DAFoam, puis retrouver une valeur
  scalaire de référence avant de servir à la calibration. Pour les cas
  oscillants, une dernière sauvegarde n'est pas une moyenne représentative.
- NLR7301 apporte un contrôle externe de la prédiction de décrochage et du
  biais du modèle ; il ne rend pas le cisaillement CFD expérimental. Ne pas
  ajuster le seuil pour faire passer comme acceptable un état CFD déjà
  séparé sous prétexte que l'expérience reste attachée au même angle.
- Faire une calibration préliminaire et identifier les limites pertinentes
  avant la campagne de gradients « près des limites actives ». Garder une
  validation finale indépendante, avec séparation des ensembles par géométrie.
- Le budget doit découler des directions, pas, incidences, répétitions,
  adjoints et temps mesurés. Une journée n'est pas encore un coût établi.
  Intercaler un petit pilote avec arrêt sur échec avant la campagne complète.
- La qualification de l'objectif CL reste une condition distincte à résoudre.
