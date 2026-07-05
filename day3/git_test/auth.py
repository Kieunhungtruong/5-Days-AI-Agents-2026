import os
import requests
from google_auth_oauthlib.flow import Flow
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request

# ---------------------------------------------------------------------------
# Configuration — set these via environment variables or a config file
# ---------------------------------------------------------------------------
CLIENT_SECRETS_FILE = os.getenv("GOOGLE_CLIENT_SECRETS_FILE", "client_secrets.json")
SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
]
REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI", "http://localhost:8080/callback")


def login() -> str:
    """
    Initiates the Google OAuth2 login flow.

    Returns:
        str: The Google authorization URL the user should be redirected to.

    Usage:
        auth_url = login()
        # Redirect the user to auth_url in your web framework.
    """
    flow = Flow.from_client_secrets_file(
        CLIENT_SECRETS_FILE,
        scopes=SCOPES,
        redirect_uri=REDIRECT_URI,
    )
    auth_url, state = flow.authorization_url(
        access_type="offline",   # request a refresh token
        include_granted_scopes="true",
        prompt="select_account", # always show account chooser
    )
    print(f"[Google Login] Redirect user to:\n{auth_url}")
    return auth_url, state


def handle_callback(authorization_response: str, state: str) -> dict:
    """
    Handles the OAuth2 callback from Google and exchanges the auth code
    for access/refresh tokens, then fetches the user's profile.

    Args:
        authorization_response (str): The full callback URL (with `code` param).
        state (str): The state token returned by login() to prevent CSRF.

    Returns:
        dict: User info containing 'id', 'email', 'name', and 'picture'.
    """
    flow = Flow.from_client_secrets_file(
        CLIENT_SECRETS_FILE,
        scopes=SCOPES,
        redirect_uri=REDIRECT_URI,
        state=state,
    )
    flow.fetch_token(authorization_response=authorization_response)

    credentials = flow.credentials
    user_info = get_user_info(credentials)
    return {
        "credentials": credentials_to_dict(credentials),
        "user": user_info,
    }


def get_user_info(credentials: Credentials) -> dict:
    """
    Fetches the authenticated user's profile from Google's userinfo endpoint.

    Args:
        credentials (Credentials): A valid Google OAuth2 credentials object.

    Returns:
        dict: User profile with keys 'id', 'email', 'name', 'picture'.
    """
    response = requests.get(
        "https://www.googleapis.com/oauth2/v3/userinfo",
        headers={"Authorization": f"Bearer {credentials.token}"},
        timeout=10,
    )
    response.raise_for_status()
    return response.json()


def refresh_credentials(credentials_dict: dict) -> Credentials:
    """
    Refreshes an expired access token using the stored refresh token.

    Args:
        credentials_dict (dict): A dict previously produced by credentials_to_dict().

    Returns:
        Credentials: A refreshed Google OAuth2 Credentials object.
    """
    credentials = Credentials(
        token=credentials_dict["token"],
        refresh_token=credentials_dict["refresh_token"],
        token_uri=credentials_dict["token_uri"],
        client_id=credentials_dict["client_id"],
        client_secret=credentials_dict["client_secret"],
        scopes=credentials_dict["scopes"],
    )
    if credentials.expired and credentials.refresh_token:
        credentials.refresh(Request())
    return credentials


def logout(credentials_dict: dict) -> bool:
    """
    Revokes the Google OAuth2 token, effectively logging the user out.

    Args:
        credentials_dict (dict): A dict previously produced by credentials_to_dict().

    Returns:
        bool: True if revocation succeeded, False otherwise.
    """
    token = credentials_dict.get("token")
    if not token:
        return False
    response = requests.post(
        "https://oauth2.googleapis.com/revoke",
        params={"token": token},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=10,
    )
    return response.status_code == 200


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def credentials_to_dict(credentials: Credentials) -> dict:
    """Serializes a Credentials object to a JSON-safe dictionary."""
    return {
        "token": credentials.token,
        "refresh_token": credentials.refresh_token,
        "token_uri": credentials.token_uri,
        "client_id": credentials.client_id,
        "client_secret": credentials.client_secret,
        "scopes": credentials.scopes,
    }
