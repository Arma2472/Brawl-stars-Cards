import json
import os
import time
import urllib.parse
import jwt
import requests
from flask import Flask, jsonify, request
from flask_cors import CORS

app = Flask(__name__)
CORS(app)  # Autorise la page GitHub Pages à appeler ce serveur

# ==========================================
# CONFIGURATION VIA VARIABLES D'ENVIRONNEMENT
# ==========================================
ISSUER_ID = os.environ.get("ISSUER_ID", "").strip()
BRAWL_API_TOKEN = os.environ.get("BRAWL_API_TOKEN", "").strip()
# Peut contenir soit le chemin d'un fichier JSON local, soit directement le contenu JSON en texte
GOOGLE_CREDS_RAW = os.environ.get("GOOGLE_CREDS_JSON", "").strip()
# Optionnel : https://api.brawlstars.com/v1 ou https://bsproxy.royaleapi.dev/v1
BRAWL_API_BASE = os.environ.get("BRAWL_API_BASE", "https://api.brawlstars.com/v1").rstrip("/")


def charger_creds() -> dict:
    if not GOOGLE_CREDS_RAW:
        raise RuntimeError("Variable GOOGLE_CREDS_JSON manquante.")
    if GOOGLE_CREDS_RAW.lstrip().startswith("{"):
        return json.loads(GOOGLE_CREDS_RAW)
    with open(GOOGLE_CREDS_RAW, "r", encoding="utf-8") as f:
        return json.load(f)


def recuperer_stats_brawl_stars(tag: str) -> dict:
    if not BRAWL_API_TOKEN:
        raise RuntimeError("Variable BRAWL_API_TOKEN manquante.")

    tag_propre = tag.strip().lstrip("#").upper()
    if not tag_propre:
        raise ValueError("Tag joueur invalide.")

    tag_encode = urllib.parse.quote(f"#{tag_propre}")
    url = f"{BRAWL_API_BASE}/players/{tag_encode}"
    headers = {
        "Authorization": f"Bearer {BRAWL_API_TOKEN}",
        "Accept": "application/json",
    }

    resp = requests.get(url, headers=headers, timeout=15)
    if resp.status_code == 404:
        raise ValueError(f"Aucun joueur trouvé pour le tag #{tag_propre}.")
    if resp.status_code == 403:
        raise RuntimeError("Accès refusé par l'API Brawl Stars (vérifiez le jeton et l'IP autorisée).")
    resp.raise_for_status()

    data = resp.json()
    club_name = (data.get("club") or {}).get("name") or "Sans club"
    nb_brawlers = len(data.get("brawlers") or [])

    return {
        "tag_propre": tag_propre,
        "pseudo": data.get("name", "Joueur"),
        "trophees": f"{data.get('trophies', 0):,}".replace(",", " "),
        "record": f"{data.get('highestTrophies', 0):,}".replace(",", " "),
        "club": club_name,
        "brawlers": f"{nb_brawlers} brawlers",
    }


def generer_lien_wallet(stats: dict, creds: dict) -> tuple[str, str]:
    if not ISSUER_ID:
        raise RuntimeError("Variable ISSUER_ID manquante.")

    tag_propre = stats["tag_propre"]
    lien_ajout_ami = f"https://link.brawlstars.com/invite/friend/fr?tag={urllib.parse.quote(tag_propre)}"

    class_id = f"{ISSUER_ID}.brawl_stars_carte_v1"
    object_id = f"{ISSUER_ID}.joueur_{tag_propre.lower()}_{int(time.time())}"

    payload = {
        "iss": creds["client_email"],
        "aud": "google",
        "typ": "savetowallet",
        "iat": int(time.time()),
        "origins": [],
        "payload": {
            "genericClasses": [
                {
                    "id": class_id,
                    "classTemplateInfo": {
                        "cardTemplateOverride": {
                            "cardRowTemplateInfos": [
                                {
                                    "twoItems": {
                                        "startItem": {
                                            "firstValue": {
                                                "fields": [
                                                    {"fieldPath": "object.textModulesData['trophees']"}
                                                ]
                                            }
                                        },
                                        "endItem": {
                                            "firstValue": {
                                                "fields": [
                                                    {"fieldPath": "object.textModulesData['record']"}
                                                ]
                                            }
                                        },
                                    }
                                },
                                {
                                    "twoItems": {
                                        "startItem": {
                                            "firstValue": {
                                                "fields": [
                                                    {"fieldPath": "object.textModulesData['club']"}
                                                ]
                                            }
                                        },
                                        "endItem": {
                                            "firstValue": {
                                                "fields": [
                                                    {"fieldPath": "object.textModulesData['brawlers']"}
                                                ]
                                            }
                                        },
                                    }
                                },
                            ]
                        }
                    },
                }
            ],
            "genericObjects": [
                {
                    "id": object_id,
                    "classId": class_id,
                    "state": "ACTIVE",
                    "hexBackgroundColor": "#1B3B8C",
                    "cardTitle": {
                        "defaultValue": {"language": "fr", "value": "Brawl Stars"}
                    },
                    "header": {
                        "defaultValue": {
                            "language": "fr",
                            "value": f"{stats['pseudo']} (#{tag_propre})",
                        }
                    },
                    "subheader": {
                        "defaultValue": {
                            "language": "fr",
                            "value": "Pass Joueur & Ajout d'Ami",
                        }
                    },
                    "textModulesData": [
                        {"id": "trophees", "header": "Trophées", "body": f"{stats['trophees']} 🏆"},
                        {"id": "record", "header": "Record", "body": f"{stats['record']} 🏆"},
                        {"id": "club", "header": "Club", "body": stats["club"]},
                        {"id": "brawlers", "header": "Brawlers", "body": stats["brawlers"]},
                    ],
                    "linksModuleData": {
                        "uris": [
                            {
                                "uri": lien_ajout_ami,
                                "description": "Ajouter en ami dans Brawl Stars",
                                "id": "friend_invite_link",
                            }
                        ]
                    },
                    "barcode": {
                        "type": "QR_CODE",
                        "value": lien_ajout_ami,
                        "alternateText": f"Ajouter #{tag_propre}",
                    },
                }
            ],
        },
    }

    token = jwt.encode(payload, creds["private_key"], algorithm="RS256")
    if isinstance(token, bytes):
        token = token.decode("utf-8")

    return f"https://pay.google.com/gp/v/save/{token}", lien_ajout_ami


@app.get("/")
def index():
    return jsonify({"status": "ok", "service": "brawl-wallet-api"})


@app.get("/api/carte")
def api_carte():
    tag = request.args.get("tag", "")
    try:
        creds = charger_creds()
        stats = recuperer_stats_brawl_stars(tag)
        save_url, friend_url = generer_lien_wallet(stats, creds)
        return jsonify({
            "ok": True,
            "stats": stats,
            "friend_invite_url": friend_url,
            "save_to_wallet_url": save_url,
        })
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
