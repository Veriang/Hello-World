"""Create an access token for the external AI content system.
The token is shown once; only its hash goes in .env (CONTENT_API_TOKEN_HASH)."""
import hashlib
import secrets

token = "cst_" + secrets.token_urlsafe(32)
print("Give this token to your content system (shown once):\n  " + token)
print("Put this line in .env:\n  CONTENT_API_TOKEN_HASH=" + hashlib.sha256(token.encode()).hexdigest())
