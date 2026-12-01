import json
import os
import time
import urllib.parse
import jwt
import requests
from flask import Flask, jsonify, request
from flask_cors import CORS
from google.auth.transport.requests import Request
from google.oauth2 import service_account

app = Flask(__name__)
CORS(app)

ISSUER_ID = os.environ.get("ISSUER_ID", "").strip()
BRAWL_API_TOKEN = os.environ.get("BRAWL_API_TOKEN", "").strip()
BRAWL_API_BASE = os.environ.get("BRAWL_API_BASE", "https://api.brawlstars.com/v1").rstrip("/")
GOOGLE_CREDS_JSON = os.environ.get("GOOGLE_CREDS_JSON", "").strip()
FRONTEND_URL = os.environ.get("FRONTEND_URL", "https://arma2472.github.io/Brawl-stars-Cards/").rstrip("/")

CLASS_SUFFIX = "brawl_stars_carte_v1"
WALLET_SCOPES = ["https://www.googleapis.com/auth/wallet_object.issuer"]
WALLET_BASE_URL = "https://walletobjects.googleapis.com/walletobjects/v1"


def charger_credentials_google() -> dict:
    if not GOOGLE_CREDS_JSON:
        raise RuntimeError("Variable d'environnement GOOGLE_CREDS_JSON manquante.")
    try:
        creds = json.loads(GOOGLE_CREDS_JSON)
    except json.JSONDecodeError as exc:
        raise RuntimeError("GOOGLE_CREDS_JSON n'est pas un JSON valide.") from exc

    if not creds.get("client_email") or not creds.get("private_key"):
        raise RuntimeError("GOOGLE_CREDS_JSON doit contenir client_email et private_key.")
    return creds


def obtenir_wallet_access_token(creds_dict: dict) -> str:
    credentials = service_account.Credentials.from_service_account_info(
        creds_dict,
        scopes=WALLET_SCOPES,
    )
    credentials.refresh(Request())
    if not credentials.token:
        raise RuntimeError("Impossible d'obtenir un access token Google Wallet.")
    return credentials.token


def recuperer_stats_brawl_stars(tag: str) -> dict:
    tag_propre = tag.strip().lstrip("#").upper()
    if not tag_propre:
        raise ValueError("Tag joueur invalide.")

    if not BRAWL_API_TOKEN:
        raise RuntimeError("Variable d'environnement BRAWL_API_TOKEN manquante.")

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


def construire_generic_class(class_id: str) -> dict:
    return {
        "id": class_id,
        "classTemplateInfo": {
            "cardTemplateOverride": {
                "cardRowTemplateInfos": [
                    {
                        "twoItems": {
                            "startItem": {
                                "firstValue": {
                                    "fields": [{"fieldPath": "object.textModulesData['trophees']"}]
                                }
                            },
                            "endItem": {
                                "firstValue": {
                                    "fields": [{"fieldPath": "object.textModulesData['record']"}]
                                }
                            },
                        }
                    },
                    {
                        "twoItems": {
                            "startItem": {
                                "firstValue": {
                                    "fields": [{"fieldPath": "object.textModulesData['club']"}]
                                }
                            },
                            "endItem": {
                                "firstValue": {
                                    "fields": [{"fieldPath": "object.textModulesData['brawlers']"}]
                                }
                            },
                        }
                    },
                ]
            }
        },
    }


def construire_generic_object(object_id: str, class_id: str, stats: dict, friend_url: str) -> dict:
    refresh_url = f"{FRONTEND_URL}/?tag={urllib.parse.quote(stats['tag_propre'])}"
    return {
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
                "value": f"{stats['pseudo']} (#{stats['tag_propre']})",
            }
        },
        "subheader": {
            "defaultValue": {"language": "fr", "value": "Pass Joueur & Ajout d'Ami"}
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
                    "uri": friend_url,
                    "description": "Ajouter en ami dans Brawl Stars",
                    "id": "friend_invite_link",
                },
                {
                    "uri": refresh_url,
                    "description": "Recharger les informations sur le site",
                    "id": "refresh_stats_link",
                },
            ]
        },
        "barcode": {
            "type": "QR_CODE",
            "value": friend_url,
            "alternateText": f"Ajouter #{stats['tag_propre']}",
        },
    }


def synchroniser_objet_wallet(access_token: str, object_id: str, generic_object: dict) -> bool:
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    encoded_id = urllib.parse.quote(object_id, safe="")
    url = f"{WALLET_BASE_URL}/genericObject/{encoded_id}"

    check_resp = requests.get(url, headers=headers, timeout=15)
    if check_resp.status_code == 200:
        patch_resp = requests.patch(url, headers=headers, json=generic_object, timeout=15)
        patch_resp.raise_for_status()
        return True
    if check_resp.status_code == 404:
        return False
    check_resp.raise_for_status()
    return False


def creer_lien_save_wallet(creds_dict: dict, generic_class: dict, generic_object: dict) -> str:
    now = int(time.time())
    claims = {
        "iss": creds_dict["client_email"],
        "aud": "google",
        "typ": "savetowallet",
        "iat": now,
        "origins": [],
        "payload": {
            "genericClasses": [generic_class],
            "genericObjects": [generic_object],
        },
    }
    token = jwt.encode(claims, creds_dict["private_key"], algorithm="RS256")
    if isinstance(token, bytes):
        token = token.decode("utf-8")
    return f"https://pay.google.com/gp/v/save/{token}"


@app.get("/")
def index():
    return jsonify({"status": "ok", "service": "brawl-stars-wallet-api"})


@app.get("/api/carte")
def generer_carte():
    if not ISSUER_ID:
        return jsonify({"ok": False, "error": "Variable ISSUER_ID manquante sur le serveur."}), 500

    tag = request.args.get("tag", "")
    try:
        creds_dict = charger_credentials_google()
        stats = recuperer_stats_brawl_stars(tag)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except RuntimeError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500
    except requests.RequestException as exc:
        return jsonify({"ok": False, "error": f"Erreur API externe : {exc}"}), 502

    tag_propre = stats["tag_propre"]
    class_id = f"{ISSUER_ID}.{CLASS_SUFFIX}"
    object_id = f"{ISSUER_ID}.joueur_{tag_propre.lower()}"
    friend_url = f"https://link.brawlstars.com/invite/friend/fr?tag={tag_propre}"

    generic_class = construire_generic_class(class_id)
    generic_object = construire_generic_object(object_id, class_id, stats, friend_url)

    try:
        access_token = obtenir_wallet_access_token(creds_dict)
        deja_mis_a_jour = synchroniser_objet_wallet(access_token, object_id, generic_object)
        save_url = creer_lien_save_wallet(creds_dict, generic_class, generic_object)
    except requests.RequestException as exc:
        return jsonify({"ok": False, "error": f"Erreur API Google Wallet : {exc}"}), 502
    except RuntimeError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500

    return jsonify(
        {
            "ok": True,
            "updated_existing": deja_mis_a_jour,
            "stats": stats,
            "friend_invite_url": friend_url,
            "save_to_wallet_url": save_url,
        }
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
