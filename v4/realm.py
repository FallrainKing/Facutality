"""Generate a first-boot realm file in a private deployment directory (never commit it)."""

import json, os, secrets
from pathlib import Path


def build(origin, client_secret, smtp):
    return dict(
        realm="factuality",
        displayName="Factuality",
        enabled=True,
        sslRequired="all",
        registrationAllowed=False,
        registrationEmailAsUsername=True,
        loginWithEmailAllowed=True,
        duplicateEmailsAllowed=False,
        verifyEmail=True,
        resetPasswordAllowed=True,
        bruteForceProtected=True,
        permanentLockout=False,
        failureFactor=5,
        internationalizationEnabled=True,
        supportedLocales=["zh-CN", "en"],
        defaultLocale="zh-CN",
        passwordPolicy="length(12) and notUsername and notEmail",
        smtpServer=smtp,
        actionTokenGeneratedByUserLifespan=900,
        otpPolicyType="totp",
        otpPolicyAlgorithm="HmacSHA1",
        otpPolicyInitialCounter=0,
        otpPolicyDigits=6,
        otpPolicyPeriod=30,
        otpPolicyLookAheadWindow=1,
        requiredActions=[
            dict(
                alias=k,
                name=name,
                providerId=k,
                enabled=True,
                defaultAction=k == "CONFIGURE_TOTP",
                priority=p,
            )
            for k, name, p in [
                ("VERIFY_EMAIL", "Verify Email", 10),
                ("CONFIGURE_TOTP", "Configure OTP", 20),
                ("UPDATE_PASSWORD", "Update Password", 30),
                ("UPDATE_PROFILE", "Update Profile", 40),
                ("VERIFY_PROFILE", "Verify Profile", 50),
                ("CONFIGURE_RECOVERY_AUTHN_CODES", "Recovery codes", 60),
            ]
        ],
        clients=[
            dict(
                clientId="factuality-web",
                secret=client_secret,
                protocol="openid-connect",
                enabled=True,
                publicClient=False,
                standardFlowEnabled=True,
                directAccessGrantsEnabled=False,
                serviceAccountsEnabled=False,
                implicitFlowEnabled=False,
                redirectUris=[origin + "/api/identity/callback"],
                attributes={
                    "pkce.code.challenge.method": "S256",
                    "post.logout.redirect.uris": origin + "/",
                },
                defaultClientScopes=["profile", "email", "roles", "web-origins", "acr"],
            )
        ],
    )


if __name__ == "__main__":
    os.umask(0o077)
    d = Path("private")
    d.mkdir(exist_ok=True)
    smtp = json.loads((d / "smtp.json").read_text())
    if smtp.get("auth") == "true":
        smtp["password"] = (d / "smtp-password").read_text().strip()
    target = d / "realm.json"
    if target.exists():
        raise SystemExit("Realm already provisioned")
    if not (d / "oidc").exists():
        (d / "oidc").write_text(secrets.token_urlsafe(48))
    target.write_text(
        json.dumps(
            build(
                os.environ["FAC_APP_ORIGIN"].rstrip("/"),
                (d / "oidc").read_text().strip(),
                smtp,
            )
        )
    )
