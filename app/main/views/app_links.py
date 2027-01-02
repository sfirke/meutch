"""Files that let the mobile app open the website's share links.

iOS and Android fetch these to check that the app and the site belong together.
Each is a 404 until its config value is set.
"""

from flask import abort, current_app, jsonify

from app.main import bp as main_bp

ANDROID_PACKAGE_NAME = "com.meutch.app"


@main_bp.route("/.well-known/apple-app-site-association")
def apple_app_site_association():
    app_id = current_app.config["IOS_APP_ID"]
    if not app_id:
        abort(404)

    return jsonify(
        {
            "applinks": {
                "details": [{"appIDs": [app_id], "components": [{"/": "/share/*"}]}],
            }
        }
    )


@main_bp.route("/.well-known/assetlinks.json")
def android_asset_links():
    fingerprints = current_app.config["ANDROID_CERT_FINGERPRINTS"]
    if not fingerprints:
        abort(404)

    return jsonify(
        [
            {
                "relation": ["delegate_permission/common.handle_all_urls"],
                "target": {
                    "namespace": "android_app",
                    "package_name": ANDROID_PACKAGE_NAME,
                    "sha256_cert_fingerprints": fingerprints,
                },
            }
        ]
    )
