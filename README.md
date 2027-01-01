# Pilotage Z21

Logiciel de pilotage de réseau de train miniature pour centrale **Roco / Fleischmann Z21**, utilisable depuis un navigateur (PC, tablette, téléphone).

![TCO d'exploitation](docs/images/tco.png)

## Ce qu'il sait faire

- **Éditeur de TCO** intégré : voies (horizontales, verticales, diagonales), ponts, cantons, zones de détection sous aiguilles, aiguilles simples et TJD, heurtoirs, textes, plusieurs pages reliées par des renvois (un niveau par page). Les liaisons entre cantons sont **calculées automatiquement** à partir du dessin (boucles de retournement comprises).
- **TCO d'exploitation** : occupation des cantons en temps réel, commande des aiguilles d'un clic, pose d'un train, lancement d'un trajet par glisser-déposer.
- **Conduite manuelle** : pupitres de locos (vitesse en km/h réels, sens, fonctions F0–F28).
- **Trajets automatiques** : recherche du chemin, positionnement des aiguilles, réservation des cantons, ralentissement et arrêt précis au marqueur, arrêt avant un canton occupé, gares à plusieurs voies, prise en compte de la longueur du train, inertie logicielle, actions avant le départ (délai, annonce, sifflet…).
- **Séquences et animations** : enchaînements de trajets, pauses, choix au hasard, boucles, plusieurs trains en même temps.
- **Train de nettoyage** : une loco parcourt automatiquement tous les cantons libres, en s'intercalant dans le trafic.
- **Table horaire** : départs de trajets et de séquences à heure fixe sur une horloge accélérée, avec gestion des retards et tableau des départs.
- **Étalonnage des locos** : courbe de vitesse (avant / arrière) et freinage, mesurés automatiquement sur un circuit d'étalonnage paramétrable.
- **Mesure automatique des longueurs** de cantons.
- **Signaux à 3 feux** automatiques, **marqueurs d'action** (sifflet, cloche… à un point donné d'un canton), **sons et annonces en gare** joués par l'ordinateur (fichiers audio ou synthèse vocale, adaptés au train).
- **Aiguilles talonnables** (adresse 0) suivies par le logiciel.
- Rétrosignalisation **LocoNet, CAN et R-Bus** ; seconde Z21 facultative dédiée à la traction.
- **Mode simulation** : tout s'essaie sans matériel.
- Sauvegarde / restauration complète en un fichier JSON.

## Installation

1. Installer **Python 3.8 ou plus récent** : <https://www.python.org/downloads/>
   (sous Windows, cocher « Add Python to PATH » pendant l'installation).
2. Télécharger ce dépôt (bouton **Code → Download ZIP**) et le décompresser dans un dossier, par exemple `C:\Pilotage_Z21`.

Aucune autre bibliothèque n'est nécessaire : le logiciel n'utilise que Python standard.

## Premier lancement

| Pour… | Windows | Linux / macOS |
|---|---|---|
| Essayer le réseau de démonstration (sans matériel) | `essayer_la_demo.bat` | `./essayer_la_demo.sh` |
| Préparer son réseau sans matériel (Z21 simulée) | `lancer_simulation.bat` | `./lancer_simulation.sh` |
| Piloter le vrai réseau | `lancer.bat` | `./lancer.sh` |

Le navigateur s'ouvre tout seul sur <http://localhost:8080> (la démonstration sur <http://localhost:8081>).
Depuis une tablette ou un téléphone du même réseau local : `http://<adresse-du-PC>:8080`.

La démonstration tourne dans un sous-dossier `demo` séparé : elle ne touche pas à vos propres données.

Options de la ligne de commande : `python app.py [--sim] [--ip 192.168.0.111] [--web-port 8080] [--no-browser] [--config autre_reseau.json]`

## Documentation

- **[Guide d'utilisation](GUIDE.md)** : toutes les fonctions, onglet par onglet, et la marche à suivre pour un nouveau réseau.

## Matériel testé

- Z21 (adresse par défaut 192.168.0.111, port UDP 21105).
- Détecteurs d'occupation LocoNet, CAN (modules type 10808) et R-Bus.
- Décodeurs d'aiguilles et de signaux DCC commandés par la Z21.

## Auteur et licence

Auteur : **philippech2008**.

Distribué sous licence **MIT** (voir le fichier [LICENSE](LICENSE)) : chacun peut utiliser, modifier et redistribuer ce logiciel librement, à condition de conserver la mention de l'auteur et de la licence.

## Avertissement

Logiciel d'amateur, fourni tel quel, sans garantie. Gardez toujours un œil sur le réseau et la main près du bouton **ARRÊT D'URGENCE** (présent en haut de chaque écran) pendant les trajets automatiques, les mesures et les étalonnages.

*Z21 est une marque de Modelleisenbahn GmbH (Roco / Fleischmann). Ce projet n'est pas affilié au fabricant.*
