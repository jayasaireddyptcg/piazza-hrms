"""
Microsoft Graph API Client — Enterprise Grade.
Token caching, auto-refresh, rate-limit backoff, 404 detection,
UPN conflict resolution, re-hire account re-enable.
"""
import asyncio
import logging
import secrets
import string
import time

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

GRAPH_BASE = "https://graph.microsoft.com/v1.0"
MAX_RETRIES = 3
BACKOFF_BASE = 1.5


class GraphAPIError(Exception):
    def __init__(self, method: str, path: str, status_code: int, body: dict):
        self.method = method
        self.path = path
        self.status_code = status_code
        self.body = body
        error = body.get("error", {})
        self.code = error.get("code", "unknown")
        self.message = error.get("message", str(body))
        super().__init__(f"Graph {method} {path} -> {status_code}: {self.code} - {self.message}")

class GraphNotFoundError(GraphAPIError):
    pass

class GraphConflictError(GraphAPIError):
    pass


class GraphClient:
    _token: str | None = None
    _token_expires_at: float = 0

    @classmethod
    async def _ensure_token(cls) -> str:
        if cls._token and time.time() < cls._token_expires_at - 120:
            return cls._token
        if not settings.m365_enabled:
            raise GraphAPIError("POST", "/token", 0, {
                "error": {"code": "not_configured", "message": "M365 not configured"}
            })
        url = f"https://login.microsoftonline.com/{settings.M365_TENANT_ID}/oauth2/v2.0/token"
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(url, data={
                "grant_type": "client_credentials",
                "client_id": settings.M365_CLIENT_ID,
                "client_secret": settings.M365_CLIENT_SECRET,
                "scope": "https://graph.microsoft.com/.default",
            })
            if resp.status_code != 200:
                raise GraphAPIError("POST", "/token", resp.status_code, resp.json())
            data = resp.json()
            cls._token = data["access_token"]
            cls._token_expires_at = time.time() + data.get("expires_in", 3600)
            logger.info("Graph: token acquired")
            return cls._token

    @classmethod
    async def request(cls, method: str, path: str, **kwargs) -> dict:
        last_exc = None
        for attempt in range(MAX_RETRIES):
            try:
                token = await cls._ensure_token()
                headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
                async with httpx.AsyncClient(timeout=30) as client:
                    resp = await client.request(method, f"{GRAPH_BASE}{path}", headers=headers, **kwargs)
                    if resp.status_code == 401 and attempt == 0:
                        cls._token = None
                        continue
                    if resp.status_code == 429:
                        retry_after = int(resp.headers.get("Retry-After", 30))
                        logger.warning(f"Graph 429 rate-limited, waiting {retry_after}s")
                        await asyncio.sleep(retry_after)
                        continue
                    if resp.status_code == 204:
                        return {"_status": 204}
                    body = resp.json() if resp.content else {}
                    if resp.status_code == 404:
                        raise GraphNotFoundError(method, path, 404, body)
                    if resp.status_code == 409:
                        raise GraphConflictError(method, path, 409, body)
                    if resp.status_code >= 400:
                        raise GraphAPIError(method, path, resp.status_code, body)
                    return body
            except (httpx.ConnectError, httpx.TimeoutException, httpx.ReadTimeout) as e:
                wait = BACKOFF_BASE ** (attempt + 1)
                logger.warning(f"Graph network error (attempt {attempt+1}): {e}, retrying in {wait:.1f}s")
                last_exc = GraphAPIError(method, path, 0, {"error": {"code": "network_error", "message": str(e)}})
                await asyncio.sleep(wait)
        raise last_exc or GraphAPIError(method, path, 0, {"error": {"code": "max_retries", "message": "Exhausted retries"}})

    @classmethod
    async def get(cls, path, **kw):
        return await cls.request("GET", path, **kw)

    @classmethod
    async def post(cls, path, **kw):
        return await cls.request("POST", path, **kw)

    @classmethod
    async def patch(cls, path, **kw):
        return await cls.request("PATCH", path, **kw)

    @classmethod
    async def put(cls, path, **kw):
        return await cls.request("PUT", path, **kw)

    @classmethod
    async def delete(cls, path, **kw):
        return await cls.request("DELETE", path, **kw)


def generate_temp_password(length: int = 16) -> str:
    lo, up, dg, sp = string.ascii_lowercase, string.ascii_uppercase, string.digits, "!@#$%&*"
    pw = [secrets.choice(up), secrets.choice(lo), secrets.choice(dg), secrets.choice(sp)]
    pw += [secrets.choice(lo + up + dg + sp) for _ in range(length - 4)]
    secrets.SystemRandom().shuffle(pw)
    return "".join(pw)


# === Account Operations ===

async def find_existing_user(email: str, domain: str) -> dict | None:
    try:
        result = await GraphClient.get(
            f"/users?$filter=mail eq '{email}' or userPrincipalName eq '{email}'"
            f"&$select=id,userPrincipalName,accountEnabled,displayName,mail"
        )
        users = result.get("value", [])
        if users:
            return users[0]
    except GraphAPIError:
        pass
    parts = email.split("@")[0].split(".")
    if len(parts) >= 2:
        base_upn = f"{parts[0].lower()}.{parts[1].lower()}@{domain}"
        try:
            result = await GraphClient.get(
                f"/users?$filter=userPrincipalName eq '{base_upn}'"
                f"&$select=id,userPrincipalName,accountEnabled,displayName,mail"
            )
            users = result.get("value", [])
            if users:
                return users[0]
        except GraphAPIError:
            pass
    return None


async def create_user_with_conflict_resolution(
    first_name: str, last_name: str,
    job_title: str | None = None, department: str | None = None,
) -> dict:
    domain = settings.M365_DOMAIN
    base_nickname = f"{first_name.lower()}.{last_name.lower()}"
    temp_password = generate_temp_password()

    existing = await find_existing_user(f"{base_nickname}@{domain}", domain)
    if existing:
        if not existing.get("accountEnabled", True):
            user_id = existing["id"]
            await GraphClient.patch(f"/users/{user_id}", json={
                "accountEnabled": True,
                "passwordProfile": {"forceChangePasswordNextSignIn": True, "password": temp_password},
            })
            if job_title:
                await GraphClient.patch(f"/users/{user_id}", json={"jobTitle": job_title})
            if department:
                await GraphClient.patch(f"/users/{user_id}", json={"department": department})
            logger.info(f"Graph: Re-enabled {existing['userPrincipalName']} (re-hire)")
            return {"id": user_id, "userPrincipalName": existing["userPrincipalName"],
                    "temp_password": temp_password, "was_rehire": True}
        else:
            logger.info(f"Graph: Active user already exists: {existing['userPrincipalName']}")
            return {"id": existing["id"], "userPrincipalName": existing["userPrincipalName"],
                    "temp_password": None, "was_rehire": False, "already_active": True}

    for attempt in range(5):
        suffix = "" if attempt == 0 else str(attempt + 1)
        nickname = f"{base_nickname}{suffix}"
        upn = f"{nickname}@{domain}"
        user_data = {
            "accountEnabled": True, "displayName": f"{first_name} {last_name}",
            "givenName": first_name, "surname": last_name,
            "mailNickname": nickname, "userPrincipalName": upn,
            "usageLocation": settings.M365_USAGE_LOCATION,
            "passwordProfile": {"forceChangePasswordNextSignIn": True, "password": temp_password},
        }
        if job_title:
            user_data["jobTitle"] = job_title
        if department:
            user_data["department"] = department
        try:
            result = await GraphClient.post("/users", json=user_data)
            logger.info(f"Graph: Created user {upn}")
            return {"id": result["id"], "userPrincipalName": upn,
                    "temp_password": temp_password, "was_rehire": False}
        except GraphConflictError:
            logger.warning(f"Graph: UPN conflict for {upn}, trying next")
            continue

    raise GraphAPIError("POST", "/users", 409, {
        "error": {"code": "upn_exhausted", "message": f"All UPN variants taken for {base_nickname}"}
    })


async def set_manager(user_id: str, manager_entra_id: str) -> None:
    await GraphClient.put(f"/users/{user_id}/manager/$ref",
        json={"@odata.id": f"{GRAPH_BASE}/users/{manager_entra_id}"})

async def disable_user(user_id: str) -> None:
    await GraphClient.patch(f"/users/{user_id}", json={"accountEnabled": False})

async def enable_user(user_id: str) -> None:
    await GraphClient.patch(f"/users/{user_id}", json={"accountEnabled": True})

async def revoke_sessions(user_id: str) -> None:
    await GraphClient.post(f"/users/{user_id}/revokeSignInSessions")

async def user_exists(user_id: str) -> bool:
    try:
        await GraphClient.get(f"/users/{user_id}?$select=id")
        return True
    except GraphNotFoundError:
        return False


# === License Operations ===

async def check_license_availability(sku_id: str | None = None) -> dict:
    target = sku_id or settings.M365_LICENSE_SKU_ID
    if not target:
        return {"sku_id": "", "sku_name": "Not configured", "total": 0, "consumed": 0, "available": 0}
    result = await GraphClient.get("/subscribedSkus")
    for sku in result.get("value", []):
        if sku["skuId"] == target:
            total = sku.get("prepaidUnits", {}).get("enabled", 0)
            consumed = sku.get("consumedUnits", 0)
            return {"sku_id": sku["skuId"], "sku_name": sku.get("skuPartNumber", ""),
                    "total": total, "consumed": consumed, "available": total - consumed}
    return {"sku_id": target, "sku_name": "Unknown SKU", "total": 0, "consumed": 0, "available": 0}

async def get_user_licenses(user_id: str) -> list[dict]:
    try:
        result = await GraphClient.get(f"/users/{user_id}/licenseDetails")
        return [{"skuId": l["skuId"], "skuPartNumber": l.get("skuPartNumber", "")} for l in result.get("value", [])]
    except GraphNotFoundError:
        return []

async def assign_license(user_id: str, sku_id: str | None = None) -> dict:
    target = sku_id or settings.M365_LICENSE_SKU_ID
    return await GraphClient.post(f"/users/{user_id}/assignLicense",
        json={"addLicenses": [{"skuId": target, "disabledPlans": []}], "removeLicenses": []})

async def remove_all_licenses(user_id: str) -> list[str]:
    licenses = await get_user_licenses(user_id)
    if not licenses:
        return []
    remove_ids = [l["skuId"] for l in licenses]
    await GraphClient.post(f"/users/{user_id}/assignLicense",
        json={"addLicenses": [], "removeLicenses": remove_ids})
    return remove_ids


# === Group Operations ===

async def add_to_groups(user_id: str, group_names: list[str] | None = None) -> list[dict]:
    names = group_names
    if not names and settings.M365_DEFAULT_GROUPS:
        names = [g.strip() for g in settings.M365_DEFAULT_GROUPS.split(",") if g.strip()]
    if not names:
        return []
    results = []
    for name in names:
        try:
            search = await GraphClient.get(f"/groups?$filter=displayName eq '{name}'&$select=id,displayName")
            groups = search.get("value", [])
            if not groups:
                results.append({"group_name": name, "group_id": None, "status": "NOT_FOUND"})
                continue
            gid = groups[0]["id"]
            await GraphClient.post(f"/groups/{gid}/members/$ref",
                json={"@odata.id": f"{GRAPH_BASE}/directoryObjects/{user_id}"})
            results.append({"group_name": name, "group_id": gid, "status": "ADDED"})
        except GraphConflictError:
            results.append({"group_name": name, "group_id": None, "status": "ALREADY_MEMBER"})
        except GraphAPIError as e:
            results.append({"group_name": name, "group_id": None, "status": f"FAILED:{e.code}"})
    return results

async def remove_from_all_groups(user_id: str) -> list[dict]:
    result = await GraphClient.get(f"/users/{user_id}/memberOf?$select=id,displayName,@odata.type")
    results = []
    for m in result.get("value", []):
        if m.get("@odata.type") != "#microsoft.graph.group":
            continue
        gid, gname = m["id"], m.get("displayName", m["id"])
        try:
            await GraphClient.delete(f"/groups/{gid}/members/{user_id}/$ref")
            results.append({"group_name": gname, "status": "REMOVED"})
        except GraphAPIError as e:
            results.append({"group_name": gname, "status": f"FAILED:{e.code}"})
    return results


# === Live Fetch (read-only) ===

async def fetch_user_profile(user_id: str) -> dict:
    return await GraphClient.get(
        f"/users/{user_id}?$select=id,displayName,givenName,surname,jobTitle,"
        "department,officeLocation,mobilePhone,businessPhones,mail,"
        "userPrincipalName,accountEnabled,createdDateTime,"
        "employeeId,companyName,city,country,state"
    )

async def fetch_user_groups(user_id: str) -> list[dict]:
    result = await GraphClient.get(
        f"/users/{user_id}/memberOf?$select=id,displayName,groupTypes,securityEnabled,mailEnabled,description"
    )
    groups = []
    for item in result.get("value", []):
        if item.get("@odata.type") != "#microsoft.graph.group":
            continue
        gt = item.get("groupTypes", [])
        gtype = "m365" if "Unified" in gt else "security" if item.get("securityEnabled") else "distribution" if item.get("mailEnabled") else "other"
        groups.append({"id": item["id"], "displayName": item.get("displayName", ""),
                       "type": gtype, "description": item.get("description", "")})
    return groups

async def fetch_user_devices(user_id: str) -> list[dict]:
    result = await GraphClient.get(
        f"/users/{user_id}/managedDevices?$select=id,deviceName,operatingSystem,osVersion,"
        "model,manufacturer,complianceState,isEncrypted,lastSyncDateTime,"
        "enrolledDateTime,serialNumber"
    )
    return [{k: d.get(k) for k in [
        "id", "deviceName", "manufacturer", "model", "operatingSystem", "osVersion",
        "complianceState", "isEncrypted", "lastSyncDateTime", "enrolledDateTime", "serialNumber",
    ]} for d in result.get("value", [])]

async def fetch_user_sign_in(user_id: str) -> dict:
    try:
        result = await GraphClient.get(f"/users/{user_id}?$select=signInActivity")
        a = result.get("signInActivity", {})
        return {"lastSignInDateTime": a.get("lastSignInDateTime"),
                "lastNonInteractiveSignInDateTime": a.get("lastNonInteractiveSignInDateTime")}
    except GraphAPIError as e:
        if "Authorization_RequestDenied" in str(e.code):
            return {"_error": "Requires Entra ID P1/P2"}
        raise


# === Email via Graph ===

async def send_mail(sender: str, to: list[str], subject: str, body_html: str,
                    cc: list[str] | None = None) -> dict:
    message = {
        "subject": subject,
        "body": {"contentType": "HTML", "content": body_html},
        "toRecipients": [{"emailAddress": {"address": a}} for a in to],
    }
    if cc:
        message["ccRecipients"] = [{"emailAddress": {"address": a}} for a in cc]
    return await GraphClient.post(f"/users/{sender}/sendMail",
        json={"message": message, "saveToSentItems": True})
