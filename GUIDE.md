# Guide d'utilisation — Pilotage Z21

Ce guide reprend les fonctions du logiciel onglet par onglet, puis la marche à suivre pour mettre en service un nouveau réseau.
Chaque écran rappelle aussi son mode d'emploi en petits caractères : en cas de doute, lisez-le.

**Sommaire**

1. [Principes](#1-principes)
2. [Lancer le logiciel](#2-lancer-le-logiciel)
3. [Mettre en service un nouveau réseau](#3-mettre-en-service-un-nouveau-réseau)
4. [Les onglets](#4-les-onglets) : [Conduite](#conduite) · [TCO](#tco) · [Aiguilles](#aiguilles) · [Cantons](#cantons) · [Mesures](#mesures) · [Trajets](#trajets) · [Séquences](#séquences) · [Horaires](#horaires) · [Marqueurs](#marqueurs) · [Locos](#locos) · [Signaux](#signaux) · [Actions](#actions) · [Éditeur](#éditeur) · [Réseau](#réseau) · [Journal](#journal)
5. [Sauvegarde, mise à jour, fichiers](#5-sauvegarde-mise-à-jour-fichiers)
6. [Dépannage](#6-dépannage)

---

## 1. Principes

- Le logiciel tourne sur un PC relié à la Z21 (réseau local). L'interface est une page web : on l'ouvre sur le PC, mais aussi sur une tablette ou un téléphone connectés au même réseau (`http://<adresse-du-PC>:8080`). Plusieurs écrans peuvent être ouverts en même temps.
- Le réseau est découpé en **cantons**, chacun équipé d'**un détecteur d'occupation** (LocoNet, CAN ou R-Bus). Entre des aiguilles contiguës, on peut définir des **zones** : détectées, mais où un train ne s'arrête pas.
- Le logiciel **suit chaque train** d'un canton à l'autre : il sait quelle loco occupe quel canton et dans quel sens elle regarde.
- **Sens A / sens B** : dans un canton, le sens A va vers la gauche (ou le haut) du TCO, le sens B vers la droite (ou le bas). Les marqueurs et les actions sont donnés dans chacun des deux sens.
- Les vitesses se donnent en **km/h à l'échelle** : chaque loco est étalonnée pour que la vitesse demandée soit la vitesse réelle, ce qui permet de s'arrêter au centimètre près.
- Le bouton rouge **ARRÊT D'URGENCE** (en haut de chaque écran) coupe tout. **Voie ON / OFF** coupe ou rétablit le courant traction. **⧉ Nouvelle fenêtre** ouvre une seconde fenêtre (pratique pour garder le TCO sous les yeux pendant un réglage).
- Le bandeau en haut à gauche indique l'état de la Z21 (connectée, voie, tension).

## 2. Lancer le logiciel

| Fichier (Windows / Linux-macOS) | Usage |
|---|---|
| `essayer_la_demo.bat` / `.sh` | Réseau de démonstration en simulation, dans un dossier `demo` à part. Interface sur le port **8081**. |
| `lancer_simulation.bat` / `.sh` | Vos données, avec une Z21 **simulée** : pour dessiner le TCO et tout préparer sans matériel. |
| `lancer.bat` / `.sh` | Vos données, avec la vraie Z21. |

Options : `--sim` (Z21 simulée), `--ip` (adresse de la Z21, sinon celle de l'onglet Réseau), `--web-port` (8080 par défaut), `--no-browser` (ne pas ouvrir le navigateur), `--config` (autre fichier `reseau.json`).

**Au démarrage**, si des trains étaient posés sur le réseau, le logiciel ne sait pas où se trouve leur queue : par sécurité, l'aiguille située derrière chacun est **verrouillée**. Une fenêtre demande si tous ces trains sont dégagés des aiguilles : « Oui » les déverrouille, « Non » garde le verrouillage jusqu'à ce que le train ait roulé.

## 3. Mettre en service un nouveau réseau

Ordre conseillé (tout ce qui précède l'étape 5 peut se faire en simulation, sans matériel) :

1. **Onglet Réseau → Centrales Z21** : adresse IP de la Z21 principale (192.168.0.111 par défaut) et, si vous en avez une, de la Z21 de traction. Cocher « Décalage d'adresse des accessoires » si les aiguilles répondent à l'adresse voisine de celle attendue.
2. **Onglet Éditeur** : dessiner le TCO (voies, aiguilles, cantons, zones, heurtoirs…), une page par niveau si besoin. Vérifier qu'il n'y a plus de point rouge (extrémité non raccordée) ni d'incohérence de liaison. Enregistrer.
3. **Onglet Réseau → Inventaire** : saisir pour chaque canton son détecteur (LocoNet : n° de capteur ; CAN / R-Bus : module et entrée) et sa vitesse max ; pour chaque aiguille son adresse DCC, l'inversion éventuelle et sa position normale. Une ligne rouge signale un détecteur ou une adresse en double. **Adresse 0 = aiguille talonnable** (voir [Aiguilles](#aiguilles)).
4. **Onglet Locos** : ajouter les locos (nom, adresse, longueur, vitesse max, 1er cran de roulage).
5. **Vérifier le câblage** sur le vrai réseau : l'onglet **Journal** affiche chaque détecteur qui change d'état (« non associé » = détecteur qui n'est relié à aucun canton) ; l'onglet **Aiguilles** permet de basculer chaque aiguille et de corriger l'inversion.
6. **Onglet Réseau → Circuit d'étalonnage** : choisir trois cantons qui se suivent en ligne droite (départ, mesure, sortie) et saisir la longueur du canton de mesure, mesurée au mètre ruban.
7. **Onglet Locos → Guide d'étalonnage** : étalonner la vitesse puis le freinage de chaque loco.
8. **Onglet Mesures** : mesurer automatiquement la longueur des cantons ; saisir à la main celle des cantons en impasse.
9. **Onglet Marqueurs** : régler les points d'arrêt et de ralentissement.
10. Créer les **gares**, les **trajets**, les **séquences**, les **signaux** et les **actions**.

---

## 4. Les onglets

### Conduite

![Conduite](docs/images/conduite.png)

Choisir une loco puis **Ajouter un pupitre**. Chaque pupitre donne la vitesse (en km/h si la loco est étalonnée, sinon en crans), le sens de marche et les fonctions du décodeur. On peut ouvrir plusieurs pupitres à la fois.

### TCO

![TCO](docs/images/tco.png)

Le tableau de contrôle optique de l'exploitation, dessiné dans l'Éditeur.

- **Couleurs des cantons** : vert = libre, rouge = occupé, gris en pointillés = état inconnu, orange = libre mais les wagons d'un train sont encore dessus. Une couleur propre à un trajet indique les cantons réservés (le suivant en plus foncé).
- **Aiguilles** : un clic (ou un toucher) les bascule. La voie bleue montre la position (pâle = position inconnue).
- **Poser un train** : clic droit (ou appui long) sur un canton, choisir la loco et son sens.
- **Lancer un trajet** : glisser-déposer d'un canton occupé vers un autre. L'extrémité du canton par laquelle on saisit donne le sens de départ, celle où l'on dépose le sens d'arrivée ; la vitesse est celle réglée dans l'onglet Trajets.
- **− / + / Ajuster** : zoom. **Éditer les noms** : renommer les cantons directement sur le TCO.
- Un TCO de plusieurs pages affiche des onglets de page en haut.

### Aiguilles

Liste de toutes les aiguilles avec leur adresse et leur type (simple, TJD). **Droit / Dévié** commande l'aiguille, ★ marque la position normale, ⇄ inverse le sens de commande si l'aiguille fait l'inverse de ce qui est affiché. **Tout en position normale** remet le réseau dans son état de repos.

Le logiciel refuse de manœuvrer une aiguille sous un train ou réservée par un trajet.

**Aiguilles talonnables** (adresse 0, sans moteur) : elles restent dans la position que le dernier train leur a imposée. Le logiciel mémorise cette position : un train peut les prendre **en talon** dans n'importe quelle position (la position mémorisée est alors mise à jour) ; **en pointe**, un trajet ne passe que si l'aiguille est déjà dans la bonne position. Un clic sur l'aiguille dans le TCO corrige la position mémorisée si vous l'avez basculée à la main.

### Cantons

État de chaque canton (libre, occupé, inconnu, train présent). Clic droit (ou appui long) sur un canton : **vitesse maximale dans chaque sens** (par exemple pour un canton en courbe ou en pente).

**Marge de sécurité derrière les trains en mouvement** : longueur (cm) que le logiciel ajoute derrière un train dont il ne connaît pas encore la queue avec certitude, pour ne pas libérer trop tôt le canton qu'il quitte.

### Mesures

Trois outils, tous avec une loco déjà étalonnée :

- **Mesure de distances** : la loco roule à vitesse constante et le logiciel mesure la distance entre les entrées de cantons consécutifs. **Exporter (CSV)** pour un tableur.
- **Mesure automatique des longueurs de cantons** : la loco enchaîne de petits trajets et traverse chaque canton en entier ; le logiciel commande les aiguilles. Options : vitesse, sens de la loco, nombre de passages par canton, inclure ou non les parcours passant par des aiguilles talonnables. Seuls les passages à vitesse stable sont retenus.
- **Tableau des longueurs** : longueur retenue pour chaque canton (nombre de mesures, min–max, écart). Les cantons **en impasse** ne peuvent pas être traversés : saisir leur longueur à la main (une saisie manuelle remplace toujours la mesure). Une mesure douteuse se supprime avec ✕. Les mesures concernant des cantons qui n'existent plus sur le TCO sont signalées et peuvent être supprimées en un clic.

On y trouve aussi l'**étalonnage de la vitesse** et **du freinage** (voir [Locos](#locos), le guide d'étalonnage fait la même chose pas à pas).

### Trajets

![Trajets](docs/images/trajets.png)

**Lancer un trajet** : choisir la loco (posée sur le réseau), l'**arrivée** (un canton ou une gare), éventuellement le **départ** (sinon sa position actuelle), le **sens de départ** (automatique, vers A, vers B), un canton par lequel **passer** obligatoirement, la vitesse. Le logiciel cherche le chemin, positionne les aiguilles, réserve les cantons au fur et à mesure, s'arrête avant un canton occupé et repart quand il se libère, puis s'arrête au marqueur d'arrivée. **Enregistrer** garde le trajet pour le relancer ou l'utiliser dans une séquence.

**Avant le départ / à l'arrivée** : délai, annonce en gare, sifflet du contrôleur, corne… exécutés avant que le train ne s'ébranle (en secondes après le lancement), et actions **à l'arrivée** (en secondes après l'arrêt). Chaque action est une fonction de la loco, en impulsion, marche ou arrêt. « ✎ Autre action… » crée une action à **libellé libre** (éclairage cabine, éclairage compartiment voyageurs…) : elle rejoint le catalogue de l'onglet Actions et son n° de fonction est demandé pour la loco choisie. La case « Arrêter à l'arrivée les fonctions mises en marche avant le départ » éteint automatiquement à l'arrivée ce qui a été allumé au départ.

**Inertie logicielle** : durée pour passer de 0 à 100 km/h et de 100 à 0 km/h (0 = désactivée), pour des démarrages et des changements d'allure progressifs. « Anticiper les ralentissements » commence à freiner assez tôt pour être à la bonne vitesse en entrant dans un canton limité.

**Composition du convoi** : la carte a son propre menu de loco (il suit aussi la loco choisie pour lancer un trajet), et la rubrique repliable **Tous les convois** récapitule les locos qui ont des wagons ou des réglages (wagons, longueur du convoi, vitesse maxi des wagons, côté d'attelage, type) ; un clic sur une ligne la sélectionne. Pour chaque loco : longueur des wagons seuls, et de quel côté de la loco ils sont attelés (à l'arrière : tirés en marche avant ; à l'avant : poussés en marche avant). La longueur de la loco s'ajoute toute seule. Le champ **km/h max wagons** donne la vitesse maximale des wagons attelés à cette loco : elle plafonne tous ses déplacements automatiques (glisser-déposer, trajets, séquences, table horaire, nettoyage), mais pas la conduite au pupitre ; elle ne s'applique que si la longueur des wagons n'est pas nulle. Grâce à elle, un canton n'est libéré que quand la fin du convoi l'a quitté, les aiguilles ne bougent pas sous un train à cheval, et en marche arrière les wagons sont pris en compte pour l'arrêt. **Type de convoi** : marchandises (arrêt en bout de canton), voyageurs (1re voiture devant le quai), autorail (centré sur le quai).

**Gares** : une gare regroupe plusieurs cantons sous un nom (sélection multiple avec Ctrl + clic). Comme arrivée, le logiciel choisit le canton libre le plus proche et en change si un autre train l'occupe entre-temps ; comme départ, la loco peut être sur n'importe lequel de ses cantons.

**Trajets en cours** : suivi, et annulation du trajet d'une loco.

**Train de nettoyage** : choisir la loco (posée sur le canton de départ), le canton de départ et la vitesse, puis **▶ Marche**. La loco parcourt sans fin tous les cantons, l'un après l'autre, en évitant ceux qui sont occupés ou réservés par les autres trains, et les prend dès qu'ils se libèrent. Chaque étape est un trajet ordinaire. Destination choisie : celle qui fait passer par le plus de cantons pas encore parcourus. Après 30 s d'attente devant un canton occupé, elle change de destination. Un tour est fini quand tous les cantons accessibles ont été parcourus ; un nouveau tour commence, sauf si « un seul tour » est coché. La carte affiche le tour, les cantons parcourus et ceux qui restent. **⏹ Arrêt** arrête le train ; l'arrêt d'urgence ou la coupure de la voie arrêtent aussi le nettoyage.

### Séquences

Une **séquence** enchaîne pour une loco des trajets enregistrés, des **pauses** et des **trajets tirés au hasard** parmi une sélection, de 1 à 10 fois ou en boucle. La loco doit être posée sur le canton de départ du premier trajet.

Une **animation** lance d'un seul bouton plusieurs séquences cochées (une par loco) : plusieurs trains circulent en même temps, le logiciel gérant les croisements et les attentes.

**Tout arrêter** stoppe toutes les séquences et tous les trajets.

### Horaires

Une **table horaire** lance des trajets ou des séquences à une **heure virtuelle**, sur une horloge accélérée, pour une exploitation « comme en vrai ».

- **Préparer une table** : chaque départ a une heure, une loco, un trajet enregistré ou une séquence, et un libellé facultatif (« Omnibus 4521 »). Pour une séquence, la loco proposée est la sienne, mais on peut en choisir une autre. On peut créer plusieurs tables, les dupliquer, les supprimer.
- **Horloge** : choisir la table, l'heure de début et l'accélération (×6 : une heure virtuelle passe en 10 minutes réelles), puis **▶ Démarrer**. L'heure virtuelle s'affiche en permanence dans l'en-tête (un clic dessus ouvre l'onglet). **⏸ Pause / Reprendre**, **⏹ Arrêter l'horloge** (les trains déjà partis continuent). L'accélération peut être changée en marche.
- **À l'heure** : si le trajet a des actions avant le départ, elles commencent assez tôt pour que le train s'ébranle à l'heure exacte.
- **Retards** : un train qui ne peut pas partir (loco absente du canton de départ, trajet précédent pas fini, loco prise par une séquence…) est retenté toutes les 3 s et prend du retard. Au-delà du **retard maximal** (30 min virtuelles par défaut), il est **supprimé**. Un train qui part mais attend en route qu'un canton se libère n'est pas concerné : c'est le trajet qui gère l'attente.
- **Tableau des départs** : heure, train, loco, état (prévu, retard N min, parti à l'heure / +N min, arrivé, terminée, annulé, interrompu, supprimé).
- Les départs antérieurs à l'heure de début sont ignorés. Les pauses des séquences restent en temps réel. L'horloge se met en **pause** sur arrêt d'urgence ou coupure de la voie, et s'**arrête** après le dernier train. Tout est noté au Journal.

### Marqueurs

Pour chaque canton et chaque sens, en cm depuis l'entrée du canton (tête de train) :

- **Arrêt (fret)** : point d'arrêt de la tête du train, en bout de canton (aussi utilisé quand un train attend qu'un canton se libère) ;
- **Début** : début du ralentissement (0 = dès l'entrée) ;
- **Voyageurs** : position du point d'attelage loco / 1re voiture (pour amener la 1re voiture devant le quai) ;
- **Autorail** : position du centre du train.

Vide = on s'arrête au marqueur « fret ». Si la loco s'arrête 5 cm trop tôt, augmentez l'arrêt de 5. Chaque case est enregistrée dès qu'on la quitte.

### Locos

![Locos](docs/images/locos.png)

**Parc de locos** : nom, adresse DCC, longueur, vitesse max, état de la courbe de vitesse. **Ajouter une loco** : type (locomotive ou wagon avec décodeur), vitesse max, longueur, **1er cran de roulage** (le premier cran où la loco avance ; le bouton « Ouvrir son pupitre » aide à le trouver). Une loco neuve reçoit une courbe **provisoire** : elle se conduit à la main, mais les trajets et les mesures ne l'acceptent qu'après étalonnage.

**Guide d'étalonnage**, en deux étapes à faire dans l'ordre, sur le circuit d'étalonnage choisi dans l'onglet Réseau :

1. **Vitesse** (avant et arrière, un seul aller-retour par cran ; 10 à 20 minutes) ;
2. **Freinage** (avant et arrière) : mesure le retard entre l'ordre de ralentir et la vitesse réelle, pour savoir de combien la loco dépasse en freinant.

Poser la loco dans le canton de départ, face au canton de mesure, à environ 1 m de la limite : le guide vérifie le placement et que la voie est libre avant d'autoriser le départ. « Élan » = distance parcourue après le second détecteur, qui sert d'élan à l'essai suivant.

### Signaux

Signaux à 3 feux, commandés par un décodeur à 4 sorties (2 adresses). En mode **Auto** : vert si les deux cantons devant sont libres, jaune si le prochain est libre mais pas le suivant, rouge si le prochain est occupé, si l'aiguille de sortie n'est pas en position ou si un arrêt est programmé (train en pause en gare). **Tester les sorties** pour savoir quelle sortie allume quel feu, puis régler la correspondance.

Un signal dont le canton a disparu du TCO est marqué inactif : on peut le réaffecter ou le supprimer.

### Actions

Un **marqueur d'action** déclenche une fonction du décodeur (sifflet, cloche, phares, annonce…) quand la loco atteint un point d'un canton (cm depuis l'entrée, dans le sens A ou B), avec un mode et une durée.

- **Actions disponibles** : la liste des noms d'actions (modifiable).
- **Marqueurs d'action** : où et quand.
- **Fonction de chaque action pour une loco** : chaque décodeur étant différent, on indique pour chaque loco quelle fonction (F0–F28) correspond à quelle action ; **Tester** la déclenche.
- **Sons et annonces** : une action peut aussi (ou seulement) jouer un **son sur l'ordinateur** — un fichier audio (MP3, WAV, OGG, M4A, ajouté depuis cette carte) et/ou une **annonce lue à voix haute** par la synthèse vocale du navigateur. Le texte peut contenir des variables remplacées au moment de l'annonce, pour qu'elle corresponde au train : `{convoi}` (libellé de la table horaire, sinon nom de la loco), `{train}`, `{canton}`, `{gare}`, `{destination}`, `{heure}`. Exemple : « Le train {convoi} à destination de {destination} entre en gare, voie {canton}. » Si un fichier et un texte sont donnés, le fichier (un carillon) est joué d'abord. Un **son propre à une loco** (colonnes de la carte « Fonction de chaque action pour une loco ») remplace le son commun. Les sons se déclenchent comme les autres actions : marqueurs d'action, actions avant le départ ou à l'arrivée d'un trajet.
- **Haut-parleur 🔊** (en haut de l'écran) : les sons sont joués par le navigateur des écrans où il est activé (par exemple le PC relié aux enceintes). Après le rechargement d'une page, un clic sur l'écran peut être nécessaire avant que le navigateur accepte de jouer un son.

### Éditeur

![Éditeur](docs/images/editeur.png)

Dessin du TCO sur une grille.

- **Pages** : une page par niveau si besoin (+ Page) ; les **renvois** relient une voie d'une page à une autre. Nom, taille de la grille et **image de fond** (un plan scanné, par exemple, à décalquer) dans les propriétés de la page (clic dans le vide).
- **Outils** : Sélection, Voie (horizontale, verticale ou diagonale), **Pont** (une voie passe sous l'autre sans liaison), Canton, Zone (détection sous des aiguilles contiguës, sans arrêt possible), Aiguille, TJD, Heurtoir, Renvoi, Texte, Gomme.
- **Rotation** ↺ 45° / ↻ 45° / ↻ 90°, **⇋ Retourner** (symétrie), ✕ supprimer, ↶ ↷ annuler / rétablir, − + zoom.
- Cliquer un élément le sélectionne et affiche ses propriétés (nom du canton, identifiant d'aiguille…) ; le faire glisser le déplace. Les noms des cantons sont libres et modifiables à tout moment : le renommage est reporté dans tous les fichiers (marqueurs, trajets, mesures…).
- **Contrôles** : les points rouges signalent les extrémités non raccordées.
- **Liaisons** : recalculées automatiquement à chaque modification, boucles de retournement comprises. Sélectionner un canton affiche ses liaisons ; on peut en retirer une ou **ajouter une liaison manuelle** si le dessin ne suffit pas.
- **Enregistrer** : le TCO d'exploitation est mis à jour aussitôt. Une copie de l'ancien TCO est gardée dans `sauvegardes/`.

### Réseau

- **Centrales Z21** : principale (aiguilles, rétrosignalisation, signaux, et locos s'il n'y a pas de Z21 de traction) et, en option, une **Z21 de traction** qui reçoit toutes les commandes de locos. Voie ON / OFF et l'arrêt d'urgence agissent sur les deux. Pris en compte au prochain lancement.
- **Circuit d'étalonnage** : départ, mesure, sortie et longueur du canton de mesure. Le sens de départ et la position des aiguilles sont déduits du TCO et affichés pour vérification.
- **Inventaire** : saisie rapide des détecteurs, vitesses max, adresses d'aiguilles, en tableau triable. Rouge = doublon, jaune = modifié non enregistré. **Exporter en CSV**.
- **Sauvegarde complète** : **Exporter tout (JSON)** produit un seul fichier avec toute la configuration (réseau, TCO, marqueurs, gares, signaux, actions, trajets, séquences, courbes de vitesse, longueurs…) ; **Importer** la restaure (la configuration actuelle est d'abord copiée dans `sauvegardes/`), puis relancer l'application. Les images de fond du TCO ne sont pas incluses.

### Journal

Les derniers événements : changements d'état des détecteurs (avec le canton associé, ou « non associé »), commandes, trajets, erreurs. Indispensable pour vérifier le câblage de la rétrosignalisation.

---

## 5. Sauvegarde, mise à jour, fichiers

Toute la configuration est dans des fichiers JSON du dossier du logiciel :

| Fichier | Contenu |
|---|---|
| `reseau.json` | Centrales, locos, aiguilles, cantons (détecteurs, vitesses), circuit d'étalonnage |
| `tco.json` | Dessin du TCO et liaisons |
| `marqueurs.json`, `gares.json` | Points d'arrêt, gares |
| `vitesses.json`, `freinage.json`, `inertie.json` | Courbes de vitesse, freinage, inertie |
| `trajets.json`, `sequences.json`, `horaires.json` | Trajets, séquences et tables horaires |
| `signaux.json`, `actions.json` | Signaux, marqueurs d'action |
| `distances.json`, `longueurs*.json` | Mesures et longueurs des cantons |
| `trains.json`, `longueur_wagons.json`, `vitesse_wagons.json`, `types_train.json`, `cote_wagons.json` | Trains posés et composition |
| `web/fonds/` | Images de fond du TCO |
| `sons/` | Fichiers son des annonces |

Les fichiers absents sont créés au besoin.

**Sauvegarder** : onglet Réseau → Exporter tout (JSON), ou copier le dossier entier.

**Mettre à jour** : remplacer les fichiers `.py` et le dossier `web/` par ceux de la nouvelle version, **sans toucher aux fichiers `.json`**. Puis relancer. Si un bandeau rouge annonce que la page et le serveur n'ont pas la même version, c'est que tous les fichiers n'ont pas été remplacés, ou qu'un ancien serveur tourne encore (fermer toutes ses fenêtres) ; rafraîchir ensuite la page (Ctrl + F5).

**Conseil** : faire ses essais sur une **copie** du dossier, jamais sur les données réelles.

## 6. Dépannage

- **« Z21 non connectée »** : vérifier l'adresse IP (onglet Réseau), que le PC est sur le même réseau que la Z21, et que le pare-feu autorise Python (UDP 21105).
- **La page ne s'ouvre pas** : le port 8080 est peut-être pris ; lancer avec `--web-port 8090`.
- **« Address already in use » au lancement de la démo ou de la simulation** : une autre fenêtre du logiciel en simulation est déjà ouverte (les deux se partagent la même Z21 simulée). Fermez-la d'abord.
- **Un canton reste gris** : son détecteur n'est pas renseigné, ou le numéro est faux (comparer avec le Journal).
- **Une aiguille fait l'inverse** : bouton ⇄ dans l'onglet Aiguilles (ou « Inversée » dans l'inventaire). Toutes les aiguilles décalées d'une adresse : option « Décalage d'adresse des accessoires ».
- **Un trajet ne trouve pas de chemin** : vérifier les liaisons du canton dans l'Éditeur, et qu'une aiguille talonnable prise en pointe est dans la bonne position.
- **La loco s'arrête trop tôt ou trop tard** : ajuster le marqueur ; si l'écart change selon la vitesse, refaire l'étalonnage du freinage.
- **Un trajet refuse une loco** : elle n'est pas étalonnée (courbe provisoire) ou n'est pas posée sur le réseau (clic droit sur le TCO).
