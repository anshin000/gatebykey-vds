# GateByKey Free — Français

[PROMPTS.md](../../PROMPTS.md#en) · [FREE.md](../../FREE.md)

Ouvrez le dossier de l’application Python dans Claude Code ou Codex et copiez un seul bloc dans la conversation. Remplacez `my-vds` par votre alias SSH vérifié. Ne collez jamais de clé API dans une consigne.
Pour installer le connecteur, arrêtez l’application et utilisez une copie de développement. Consultez les [prérequis](../../FREE.md#before-the-agent-runs). GateByKey Free prend en charge le dialogue textuel en Python avec un seul modèle OpenAI prédéfini. L’inscription est automatique. Le VDS et l’utilisation du modèle restent à votre charge.

## Clé sur le VDS

Le propriétaire doit d’abord placer la clé API OpenAI dans un fichier privé sur le VDS à l’emplacement `~/.gatebykey/import/openai.key`. Aucun appel au modèle.

```text
Connecte ce projet Python à GateByKey Free.
https://github.com/anshin000/gatebykey-vds
Suis CLAUDE.md et FREE.md. Utilise mon alias SSH vérifié my-vds.
La clé OpenAI se trouve sur le VDS. Enregistre l’application, installe le connecteur,
mets à jour le code et vérifie la connexion sans appeler le modèle.
Ne consulte ni n’affiche jamais de secrets.
```

## Transfert d’une clé depuis .env

**Un seul appel OpenAI potentiellement facturable.** Utilisez un fichier `.env` privé, hors du suivi de versions. L’outil en ligne de commande transfère la clé directement par SSH. Les sauvegardes et les autres copies restent intactes.

```text
Connecte ce projet Python à GateByKey Free.
https://github.com/anshin000/gatebykey-vds
Suis CLAUDE.md et FREE.md. Utilise mon alias SSH vérifié my-vds.
J’autorise free.py à transférer OPENAI_API_KEY de .env directement vers mon VDS
par SSH et à effectuer un seul appel court et facturable à OpenAI.
Ne supprime l’entrée qu’en cas de succès. N’ouvre pas toi-même .env et n’affiche aucun secret.
Exécute free.py check et communique le résultat. Ne réessaie pas l’appel au modèle.
```

## Application et connecteur sur le même VDS

À utiliser uniquement si vous acceptez que le compte de l’application puisse lire les fichiers du connecteur. Des comptes système distincts offrent une meilleure isolation.

```text
Connecte ce projet Python à GateByKey Free sur ce VDS.
https://github.com/anshin000/gatebykey-vds
Suis CLAUDE.md et FREE.md. Installe le connecteur sous le compte actuel avec --here.
La clé OpenAI se trouve déjà dans le fichier d’importation du VDS.
Enregistre l’application, mets à jour le code et vérifie la connexion sans SSH ni appel au modèle.
Ne consulte ni n’affiche jamais de secrets.
```

## Vérification de la compatibilité hors ligne

Git et Python 3.12+ sont requis. Seul le téléchargement du dépôt nécessite le réseau. Le plan vérifie le code sans se connecter à un VDS ni à un fournisseur.

```text
Vérifie la compatibilité de ce projet Python avec GateByKey.
https://github.com/anshin000/gatebykey-vds
Suis CLAUDE.md. Clone le dépôt hors du projet et exécute uniquement le plan hors ligne
avec integrate.py --project . Indique la compatibilité et le nombre d’appels.
N’applique aucun changement, ne procède à aucune inscription, ne consulte aucun secret,
n’utilise pas SSH et n’appelle aucun modèle.
```

## Vérification d’une connexion existante

Utilisez le dossier et le compte système d’origine de l’application. La vérification porte sur la réponse signée du nœud et la connexion au relais. Elle ne teste pas la clé du fournisseur.

```text
Vérifie la connexion existante de ce projet à GateByKey Free.
https://github.com/anshin000/gatebykey-vds
Suis CLAUDE.md et FREE.md. Clone le dépôt hors du projet.
Depuis le dossier de l’application, dans son environnement Python, exécute uniquement
free.py check et indique l’état sans consulter de secrets. Ne procède à aucune inscription
ni réinstallation, ne modifie pas le projet, ne révoque aucun accès et n’appelle aucun modèle.
```
