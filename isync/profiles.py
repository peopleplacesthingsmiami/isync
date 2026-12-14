"""Configuration profiles via MCInstall (MobileConfigService): list and remove."""
import asyncio
from . import conn
from pymobiledevice3.services.mobile_config import MobileConfigService

async def _list():
    ld = await conn.make()
    async with MobileConfigService(ld) as svc:
        return await svc.get_profile_list()

def list_profiles():
    try:
        data = asyncio.run(_list()) or {}
    except Exception as e:
        return {"error": str(e), "profiles": []}
    meta = data.get("ProfileMetadata") or {}
    order = data.get("OrderedIdentifiers") or list(meta.keys())
    out = []
    for ident in order:
        m = meta.get(ident, {}) if isinstance(meta, dict) else {}
        out.append({"identifier": ident,
                    "name": m.get("PayloadDisplayName") or ident,
                    "organization": m.get("PayloadOrganization") or "",
                    "description": m.get("PayloadDescription") or "",
                    "uuid": m.get("PayloadUUID") or "",
                    "version": m.get("PayloadVersion")})
    return {"profiles": out}

async def _supervision():
    ld = await conn.make()
    async with MobileConfigService(ld) as svc:
        try:
            return await svc.get_cloud_configuration()
        except Exception:
            return None

def supervision_status():
    try:
        cc = asyncio.run(_supervision()) or {}
    except Exception as e:
        return {"error": str(e)}
    return {"supervised": bool(cc.get("IsSupervised")),
            "organization": cc.get("OrganizationName") or cc.get("OrganizationAddress") or "",
            "mdm": bool(cc.get("IsMDMEnrolled") or cc.get("PostSetupProfileWasInstalled")),
            "raw": {k: cc.get(k) for k in
                    ("IsSupervised","OrganizationName","IsMandatory","IsMDMUnremovable","AllowPairing")
                    if k in cc}}

async def _remove(identifier):
    ld = await conn.make()
    async with MobileConfigService(ld) as svc:
        await svc.remove_profile(identifier)

def remove_profile(identifier):
    if not identifier:
        return {"ok": False, "error": "no profile identifier"}
    try:
        asyncio.run(_remove(identifier))
        return {"ok": True, "identifier": identifier}
    except Exception as e:
        return {"ok": False, "error": str(e)}
