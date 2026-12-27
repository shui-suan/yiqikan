-- One-shot, player-local reuse of mpv's own all_formats result. No extraction
-- ahead of a user request, no disk, no player properties containing a cache.
-- Keep the watch page as path; only the demuxer's input changes on a hit.
local M = {}
local AGE, LIMIT, BYTES = 90, 4, 128 * 1024

local function watch(url)
    local id, part = url:match('^https://www%.bilibili%.com/video/(%w+)/(.*)$')
    if not id then return url:match('^https://www%.bilibili%.com/bangumi/play/ep%d+$') end
    return (#id == 12 and id:match('^BV%w+$') or id:match('^av%d+$'))
           and (part == '' or part:match('^%?p=%d+$'))
end

local function media(url)
    local host = url:match('^https://([%w%.%-]+):?%d*/')
    if not host then return false end
    return host:match('%.bilivideo%.com$') or host:match('%.bilivideo%.cn$')
           or host:match('%.hdslb%.com$')
end

local function safe_stream(stream, allowed)
    -- Only byte-counted independent DASH tracks. Unknown EDL directives,
    -- playlists, subtitle tracks and ambiguous separators always miss.
    if #stream > BYTES or not stream:match('^edl://!new_stream;')
            or stream:find('[%c\\]') then return false end
    local count = 0
    for s in (stream:sub(7)..';'):gmatch('([^;]*);') do
        if s:sub(1,1) == '%' then
            local n, rest = s:match('^%%(%d+)%%(.*)$')
            if not n or #n > 5 then return false end
            n = tonumber(n)
            local tail = rest:sub(n + 1)
            if n > #rest or (tail ~= '' and not tail:match('^,length=%d+%.?%d*$'))
                    or not allowed(rest:sub(1,n)) then return false end
            count = count + 1
        elseif s ~= '' and s ~= '!new_stream' and s ~= '!no_clip' and s ~= '!no_chapters'
                and not s:match('^!delay_open,media_type=video,')
                and not s:match('^!delay_open,media_type=audio,')
                and not s:match('^!track_meta,') and not s:match('^!global_tags,') then
            return false
        end
    end
    return count > 0
end

local function plain(mp)
    if mp.get_property_native('cookies') or mp.get_property('cookies-file', '') ~= ''
            or mp.get_property('referrer', '') ~= ''
            or next(mp.get_property_native('demuxer-lavf-o', {})) then return false end
    for k in pairs(mp.get_property_native('ytdl-raw-options', {})) do
        if k ~= 'format-sort' and k ~= 'ignore-config' and k ~= 'no-cache-dir'
                and k ~= 'socket-timeout' then return false end
    end
    return true
end

function M.install(mp, page_ok, media_ok)
    page_ok, media_ok = page_ok or watch, media_ok or media
    local entries, current, last = {}, nil, nil
    local function discard(i)
        local entry = table.remove(entries, i)
        entry.timer:kill()
        return entry
    end

    local function clear()
        current, last = nil, nil
        while #entries > 0 do discard(1) end
    end

    mp.observe_property('cookies', 'bool', function(_, enabled)
        if enabled then clear() end
    end)

    local function restore(hit)
        mp.set_property_native('user-data/yiqikan-cache-hit', -1)
        mp.set_property_native('file-local-options/http-header-fields', {})
        mp.set_property('file-local-options/user-agent', hit.agent)
        mp.set_property('stream-open-filename', hit.path)
    end

    mp.add_hook('on_load', 5, function()
        local path = mp.get_property('path', '')
        local previous = last
        current, last = nil, nil
        local opts = mp.get_property_native('script-opts', {})
        if opts['yiqikan-watch-cache'] ~= 'use' or #path > 512 or not page_ok(path)
                or mp.get_property('stream-open-filename') ~= path
                or not mp.get_property_native('ytdl') then return end
        if not plain(mp) or next(mp.get_property_native('http-header-fields', {})) then
            clear()
            return
        end
        last = path
        local key = mp.get_property('ytdl-format', '') .. '\n' .. mp.get_property('ytdl-raw-options', '')
        local now = mp.get_time()
        current = {path=path, key=key, time=now, agent=mp.get_property('user-agent', '')}
        for i = #entries, 1, -1 do
            if entries[i].path == path then
                local old = discard(i)
                -- An explicit retry / recovery of the current file must always
                -- reach the extractor, even if we just saw a good first frame.
                if previous == path or old.key ~= key or current.agent ~= old.agent
                        or now - old.time >= AGE then return end
                local index = mp.get_property_number('playlist-pos', -1)
                local id = mp.get_property_number(('playlist/%d/id'):format(index))
                if not id or id < 0 then return end
                if mp.set_property_native('user-data/yiqikan-cache-hit', id)
                        and mp.set_property_native('file-local-options/http-header-fields', old.headers)
                        and mp.set_property('file-local-options/user-agent', old.ua)
                        and mp.set_property('stream-open-filename', old.stream) then
                    current.hit = true
                else
                    restore(current)
                end
                return
            end
        end
    end)

    mp.add_hook('on_load_fail', 5, function()
        if current and current.hit then
            -- Next hook is mpv's normal ytdl_hook. Never retry a cached URL.
            restore(current)
            current = nil
        end
    end)

    mp.register_event('end-file', function(e)
        current = nil
        if e.reason == 'error' then clear() end
    end)

    mp.register_event('playback-restart', function()
        local c = current
        current = nil
        if not c or c.hit or c.path ~= mp.get_property('path')
                or mp.get_property('file-format') ~= 'multi/edl'
                or not mp.get_property_native('seekable') or mp.get_property_number('duration', 0) <= 0
                or not plain(mp) or mp.get_property_number('chapters', 0) > 0 then return end
        for _, t in ipairs(mp.get_property_native('track-list', {})) do
            if t.type == 'sub' or t.external then return end
        end
        c.headers = mp.get_property_native('http-header-fields', {})
        for k, header in pairs(c.headers) do
            if type(k) ~= 'number' or type(header) ~= 'string' then return end
            local ref = header:match('^[Rr]eferer: *(.*)$')
            if ref ~= c.path and ref ~= 'https://www.bilibili.com/' then return end
        end
        c.ua = mp.get_property('user-agent', '')
        if #c.ua > 512 or c.ua:find('%c') then return end
        c.stream = mp.get_property('stream-open-filename', '')
        local remaining = AGE - (mp.get_time() - c.time)
        if remaining <= 0 or not safe_stream(c.stream, media_ok) then return end
        if #entries >= LIMIT then discard(1) end
        entries[#entries+1] = c
        c.timer = mp.add_timeout(remaining, function()
            for i, item in ipairs(entries) do
                if item == c then table.remove(entries, i); break end
            end
        end)
    end)
end

return M
