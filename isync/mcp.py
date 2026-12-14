"""iSync MCP tool table + JSON Schema builder. Shared by the engine's HTTP /mcp endpoint
(server.py) and the standalone stdio server (isync_mcp.py). Pure data, no engine imports."""

TOOLS = [
 ("isync_devices","GET","/api/devices",{},"List attached iPhones/iPads (udid, name, model)."),
 ("isync_select","POST","/api/select",{"b":["udid"]},"Select the active device by udid."),
 ("isync_device_info","GET","/api/device",{},"Selected device info: name, iOS, capacity, free space, battery."),
 ("isync_device_rename","POST","/api/device-rename",{"b":["name"]},"Rename the device. Body: name."),
 ("isync_battery","GET","/api/battery",{},"Battery health: cycle count, health %, capacity (mAh), temperature, charging."),
 ("isync_profiles","GET","/api/profiles",{},"List installed configuration profiles (name, identifier, organization)."),
 ("isync_supervision","GET","/api/supervision",{},"Supervision / MDM status: whether the device is supervised and by what organization."),
 ("isync_spyware_scan","POST","/api/spyware-scan",{"raw":1,"props":{"refresh":{"type":"boolean"}}},"MVT-style spyware scan of the latest unencrypted backup against public indicators. Body: refresh (re-fetch indicators)."),
 ("isync_profile_remove","POST","/api/profile-remove",{"b":["identifier"]},"Remove a configuration profile by its identifier."),
 ("isync_storage_compute","POST","/api/storage-compute",{},"Start the iMazing-style storage breakdown (then poll isync_storage)."),
 ("isync_storage","GET","/api/storage-breakdown",{},"Storage breakdown result/status (photos, audio, apps, docs, OS, free)."),
 ("isync_music_list","GET","/api/library",{"q":["q"]},"List the music library. Optional 'q' search filter."),
 ("isync_track","GET","/api/track",{"q":["sync_id"]},"Full metadata for one track by sync_id."),
 ("isync_playlist","GET","/api/playlist",{"q":["cpid"]},"Tracks in one playlist by container pid (cpid)."),
 ("isync_tag","POST","/api/tag",{"raw":1},"Edit one track's tags. Body: sync_id or title, changes{}, commit(bool)."),
 ("isync_find_replace","POST","/api/find-replace",{"raw":1},"Find/replace across tag fields. Body: fields[], find, repl, sync_ids[], scope_all, case_sensitive, preview, commit."),
 ("isync_delete_track","POST","/api/delete-track",{"raw":1},"Delete a track. Body: pid or sync_id, commit(bool)."),
 ("isync_ringtones_list","GET","/api/ringtones",{},"List .m4r ringtones currently on the device."),
 ("isync_ringtone_convert","POST","/api/ringtone-convert",{"file":("path","b64"),"name_from":"path"},"Convert a local audio file to an .m4r in Downloads/iSync/Ringtones. Arg: path."),
 ("isync_ringtone_add","POST","/api/ringtone-add",{"file":("path","b64"),"name_from":"path","b":["title"]},"Install a local audio file as a ringtone. Args: path; optional title (display name on the phone)."),
 ("isync_ringtone_export","POST","/api/ringtone-export",{"arr":["names"]},"Export device ringtones to the Mac. Body: names[] (from isync_ringtones_list)."),
 ("isync_ringtone_remove","POST","/api/ringtone-remove",{"b":["ident"]},"Delete a ringtone from the phone. Body: ident (its file name or GUID from isync_ringtones_list)."),
 ("isync_ringtone_rename","POST","/api/ringtone-rename",{"b":["ident","name"]},"Rename a ringtone\u2019s display name on the phone. Body: ident (file/GUID), name."),
 ("isync_add_track","POST","/api/import",{"file":("path","b64"),"name_from":"path"},"Add a local audio file to the phone's music library. Arg: path."),
 ("isync_photos_list","GET","/api/photos",{},"List photos/videos in the camera roll (DCIM)."),
 ("isync_photos_export","POST","/api/photos-export",{"arr":["paths"],"b":["dest"]},"Export photos to the Mac. Body: paths[], optional dest."),
 ("isync_files_list","GET","/api/files",{"q":["path"]},"List an AFC media directory. Query: path (default /)."),
 ("isync_files_export","POST","/api/files-export",{"arr":["paths"],"b":["dest"]},"Export device files to the Mac. Body: paths[], optional dest."),
 ("isync_file_delete","POST","/api/file-delete",{"b":["path"]},"Delete one file on the device. Body: path."),
 ("isync_apps","GET","/api/apps",{"q":["sizes"]},"List installed user apps. Query: sizes=0 to skip size calc (faster)."),
 ("isync_app_uninstall","POST","/api/app-uninstall",{"b":["bundle"]},"Uninstall an app by bundle id."),
 ("isync_backup_start","POST","/api/backup-start",{"raw":1},"Start a full device backup. Optional body: dest."),
 ("isync_backup_status","GET","/api/backup-status",{},"Backup progress/status."),
 ("isync_data_export_available","GET","/api/data-export-available",{},"Whether notes/calls/voicemail can be exported (needs an unencrypted backup)."),
 ("isync_data_export","POST","/api/data-export",{"arr":["categories"],"b":["dest"]},"Export notes/calls/voicemail from the latest unencrypted backup. Body: categories[] (calls,voicemail,notes), optional dest."),
 ("isync_backup_encryption","GET","/api/backup-encryption",{},"Whether device backup encryption is on (read-only; set it in the app so the password is user-entered)."),
 ("isync_tool","POST","/api/tool",{"b":["action"]},"Device tool. action: restart, shutdown, export-info, export-ioreg, export-processes, export-crash, export-logs, export-sysdiagnose."),
 ("isync_sysdiagnose_status","GET","/api/sysdiagnose-status",{},"Sysdiagnose capture status."),
 ("isync_console_start","POST","/api/console-start",{},"Start tailing the device system log."),
 ("isync_console","GET","/api/console",{"q":["since"]},"Read buffered console lines. Query: since (line index)."),
 ("isync_art_set","POST","/api/art-set",{"b":["sync_id"],"file":("path","image")},"Set a track's artwork from a local image file. Args: sync_id, path."),
 ("isync_art_remove","POST","/api/art-remove",{"b":["sync_id"]},"Remove a track's embedded artwork. Body: sync_id."),
 ("isync_art_from_url","POST","/api/set-cover-url",{"b":["sync_id","url"]},"Set a track's artwork from an image URL. Body: sync_id, url."),
 ("isync_find_covers","GET","/api/find-covers",{"q":["artist","title","album"]},"Search iTunes for candidate cover art. Query: artist, title, album."),
 ("isync_tag_bulk","POST","/api/tag-bulk",{"raw":1,"props":{"sync_ids":{"type":"array","items":{"type":"string"}},"changes":{"type":"object"},"commit":{"type":"boolean"}},"req":["sync_ids","changes"]},"Apply the same tag changes to many tracks. Body: sync_ids[], changes{}, commit."),
 ("isync_undo","POST","/api/apply-edits",{"raw":1,"props":{"edits":{"type":"array"},"commit":{"type":"boolean"}},"req":["edits"]},"Apply a list of edit records (used for undo/redo). Body: edits[], commit."),
 ("isync_music_export","POST","/api/export",{"arr":["sync_ids"],"b":["dest"]},"Copy tracks off the phone to the Mac. Body: sync_ids[], optional dest."),
 ("isync_delete_playlist","POST","/api/delete-playlist",{"raw":1,"props":{"container_pid":{"type":"string"},"commit":{"type":"boolean"}},"req":["container_pid"]},"Delete a playlist by container pid. Body: container_pid, commit."),
 ("isync_playlist_add","POST","/api/playlist-add",{"raw":1,"props":{"container_pid":{"type":"string"},"sync_ids":{"type":"array","items":{"type":"string"}}},"req":["container_pid","sync_ids"]},"Add tracks to a playlist. Body: container_pid, sync_ids[]."),
 ("isync_playlist_set","POST","/api/playlist-set",{"raw":1,"props":{"container_pid":{"type":"string"},"members":{"type":"array","items":{"type":"string"}},"name":{"type":"string"},"commit":{"type":"boolean"}},"req":["container_pid"]},"Set a playlist's full ordered members and/or rename it. Body: container_pid, members[], name, commit."),
 ("isync_playlist_create","POST","/api/playlist-create",{"raw":1,"props":{"name":{"type":"string"},"sync_ids":{"type":"array","items":{"type":"string"}},"commit":{"type":"boolean"}},"req":["name"]},"Create a new playlist. Body: name, optional sync_ids[] initial tracks, commit."),
 ("isync_console_stop","POST","/api/console-stop",{},"Stop tailing the device system log."),
 ("isync_track_props","GET","/api/props",{"q":["sync_id"]},"Audio properties for one track. Query: sync_id."),
 ("isync_track_fileinfo","GET","/api/fileinfo",{"q":["sync_id"]},"On-device file info for one track. Query: sync_id."),
 ("isync_music_size","GET","/api/music-size",{},"Total audio/other/free byte sizes (overview bar)."),
 ("isync_api","*","",{"raw":1},"Escape hatch: call any engine endpoint. Body: method, path, query{}, body{}."),
]

def _schema(name, spec):
    props, req = {}, []
    if spec.get("raw"):
        if name == "isync_api":
            props = {"method":{"type":"string"},"path":{"type":"string"},
                     "query":{"type":"object"},"body":{"type":"object"}}
            req = ["method","path"]
        elif spec.get("props"):
            props = dict(spec["props"]); req = list(spec.get("req", []))
        else:
            props = {"_": {"type":"object","description":"Request body fields (see description)."}}
    for k in spec.get("q", []): props[k] = {"type":"string"}
    for k in spec.get("b", []): props[k] = {"type":"string"}
    for k in spec.get("arr", []): props[k] = {"type":"array","items":{"type":"string"}}
    if "file" in spec:
        props[spec["file"][0]] = {"type":"string","description":"Absolute path to a local file on the Mac."}
        req.append(spec["file"][0])
    return {"type":"object","properties":props or {}, "required": req}

TOOL_SCHEMAS = [{"name":n,"description":d,"inputSchema":_schema(n,sp)} for (n,_m,_p,sp,d) in TOOLS]

TOOL_SCHEMAS = [{"name":n,"description":d,"inputSchema":_schema(n,sp)} for (n,_m,_p,sp,d) in TOOLS]
BY_NAME = {n:(m,p,sp) for (n,m,p,sp,_d) in TOOLS}
