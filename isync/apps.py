"""Installed-app management over installation_proxy: list (with sizes/versions) and uninstall."""
import asyncio
from . import conn
from pymobiledevice3.services.installation_proxy import InstallationProxyService

async def _list(sizes=True):
    ld = await conn.make()
    async with InstallationProxyService(ld) as ip:
        apps = await ip.get_apps(application_type="User", calculate_sizes=sizes)
    out = []
    for bid, info in (apps or {}).items():
        stat = int(info.get("StaticDiskUsage") or 0)
        dyn = int(info.get("DynamicDiskUsage") or 0)
        out.append({"bundle": bid,
                    "name": info.get("CFBundleDisplayName") or info.get("CFBundleName") or bid,
                    "version": info.get("CFBundleShortVersionString") or "",
                    "size": stat + dyn, "app": stat, "data": dyn})
    out.sort(key=lambda a: a["size"], reverse=True)
    return out

def list_apps(sizes=True):
    return asyncio.run(_list(sizes))

async def _uninstall(bundle):
    ld = await conn.make()
    async with InstallationProxyService(ld) as ip:
        await ip.uninstall(bundle)

def uninstall(bundle):
    asyncio.run(_uninstall(bundle))
    return {"ok": True}
