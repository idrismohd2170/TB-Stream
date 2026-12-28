-- Loaded by tbstream.py. Resumes each file, saves progress and adds matching subtitles.
local mp = require "mp"
local utils = require "mp.utils"

local session_path = os.getenv("TBSTREAM_SESSION")
local progress_dir = os.getenv("TBSTREAM_PROGRESS")
if not session_path or not progress_dir then return end

local function read_json(path)
    local f = io.open(path, "r")
    if not f then return nil end
    local text = f:read("*a")
    f:close()
    return utils.parse_json(text)
end

local session = read_json(session_path) or {}
local entry, position, duration

local function progress_path()
    return utils.join_path(progress_dir, entry.key .. ".json")
end

local function save()
    -- Ignore the first seconds, so opening the wrong file does not overwrite anything.
    if not entry or not duration or duration <= 0 then return end
    if not position or position < 10 then return end
    -- Judged by position only: a dropped connection also ends with reason "eof".
    local watched = position / duration >= 0.9
    local old = read_json(progress_path())
    local f = io.open(progress_path(), "w")
    if not f then return end
    -- format_json returns (json, error); only the first value may reach write().
    local json = utils.format_json({
        position = watched and 0 or position,
        duration = duration,
        watched = watched or (old and old.watched) or false,
        updated = os.time(),
    })
    f:write(json)
    f:close()
end

mp.register_event("start-file", function()
    entry, position, duration = nil, nil, nil
end)

mp.register_event("file-loaded", function()
    entry = session[mp.get_property("path", "")]
    if not entry then return end
    duration = mp.get_property_number("duration")
    local saved = read_json(progress_path())
    if saved and saved.position and saved.position > 0 then
        mp.commandv("seek", saved.position, "absolute")
        mp.osd_message("Resuming", 2)
    end
    for _, sub in ipairs(entry.subs or {}) do
        mp.command_native_async({ "sub-add", sub.url, "auto", sub.name }, function() end)
    end
end)

mp.observe_property("duration", "number", function(_, value)
    if value then duration = value end
end)

mp.observe_property("time-pos", "number", function(_, value)
    if value then position = value end
end)

mp.add_periodic_timer(5, function() save() end)
mp.observe_property("pause", "bool", function() save() end)

mp.register_event("end-file", function()
    save()
    entry = nil
end)
