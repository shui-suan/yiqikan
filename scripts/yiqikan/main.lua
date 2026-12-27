-- yiqikan：视频网站和 mpv 之间的桥（入口脚本）
--
-- 这个脚本负责：打开 mpv 的 IPC 管道、拉起伴随程序 yiqikan_companion.py、
-- 快捷键、聊天输入，以及把聊天和通知画在画面上。同步逻辑都在伴随程序里。

local mp = require 'mp'
local utils = require 'mp.utils'
local msg = require 'mp.msg'

local SCRIPT = mp.get_script_name()
local IS_WINDOWS = package.config:sub(1, 1) == '\\'

local o = {
    enabled = 'yes',
    python = 'auto',
    key_chat = 'ENTER',
    key_ready = 'Alt+r',
    key_status = 'Alt+u',
    key_playlist = 'Alt+l',
    key_connect = 'Alt+j',
    key_panel = 'Alt+p',
    chat_font_size = '26',
    -- 聊天同时作为弹幕从右往左飘
    chat_danmaku = 'yes',
    chat_danmaku_size = '34',
    chat_danmaku_seconds = '8',
    -- auto = 打开网页面板时，画面左上角不再重复显示聊天（通知照常显示）
    osd_chat = 'auto',
    chat_max_lines = '7',
    chat_timeout = '10',
}

-- 自己读配置文件：伴随程序的配置项也在同一个文件里，mp.options 会对它们报警告
local function read_conf()
    local path = mp.find_config_file('script-opts/yiqikan.conf')
    if not path then return nil end
    local f = io.open(path, 'r')
    if not f then return path end
    local first = true
    for line in f:lines() do
        if first then
            line = line:gsub('^\239\187\191', '')   -- UTF-8 BOM
            first = false
        end
        if not line:match('^%s*#') then
            local k, v = line:match('^%s*([%w_%-]+)%s*=%s*(.-)%s*$')
            if k and o[k] ~= nil then o[k] = v end
        end
    end
    f:close()
    return path
end

local conf_path = read_conf()
local cli_enabled = mp.get_opt('yiqikan-enabled')
if cli_enabled then o.enabled = cli_enabled end
-- 画面嵌在「一起看」的窗口里：提示、输入框和快捷键都由窗口的网页负责
local in_desktop = mp.get_opt('yiqikan-desktop') == 'yes'

local function is_yes(v) return v == 'yes' or v == 'true' or v == '1' or v == 'on' end

-- Syncplay 启动 mpv 时会加载 syncplayintf.lua，并用 mpv-socket 开头的管道。
-- 这时两套同步会打架，所以本插件不启动。
local function syncplay_present()
    local scripts = mp.get_property_native('options/scripts') or {}
    for _, s in ipairs(scripts) do
        if tostring(s):lower():find('syncplayintf', 1, true) then return true end
    end
    local ipc = mp.get_property('input-ipc-server', '') or ''
    return ipc:find('mpv-socket', 1, true) ~= nil
end

if not is_yes(o.enabled) then
    msg.info('yiqikan disabled in config')
    return
end
if syncplay_present() then
    msg.info('Syncplay detected, yiqikan stays inactive')
    return
end

-- Some ytdl_hook builds only set ytdl_is_live for a manifest, not for
-- split tracks (multi/edl). Read the already available JSON inside mpv;
-- no second fetch, signed stream URLs or request headers sent over IPC.
mp.add_hook('on_preloaded', 20, function()
    local host = mp.get_property('path', ''):lower():match('^https?://([^/:?#]+)')
    if host ~= 'www.youtube.com' and host ~= 'youtube.com' and host ~= 'm.youtube.com'
        and host ~= 'music.youtube.com' and host ~= 'youtu.be' then return end
    if mp.get_property('metadata/by-key/ytdl_is_live') then return end
    local key = 'user-data/mpv/ytdl/json-subprocess-result/'
    if mp.get_property_number(key .. 'status') ~= 0 then return end
    -- Non-native get_property JSON-quotes a string nested under user-data.
    local raw = mp.get_property_native(key .. 'stdout')
    if type(raw) ~= 'string' or #raw > 4 * 1024 * 1024 then return end
    local info = utils.parse_json(raw)
    if type(info) == 'table' and type(info.is_live) == 'boolean' then
        mp.set_property('metadata/by-key/ytdl_is_live', tostring(info.is_live))
    end
end)

-- 便携版单独为 B 站 DASH 轨道缩短失败等待。选项只在当前文件内生效，
-- 不接管地址、账户、清晰度选择或房间操作。外置的早期 mpv 不依赖新选项。
if in_desktop and is_yes(mp.get_opt('yiqikan-bili-tune')) and
   mp.get_property_native('option-info/curl-http-version') then
    local ok = pcall(function()
        local path = utils.join_path(mp.get_script_directory(), 'watch_cache.lua')
        dofile(path).install(mp)
    end)
    if not ok then msg.warn('watch cache unavailable, using normal extraction') end
    mp.add_hook('on_load', 5, function()
        local host = mp.get_property('path', ''):lower():match('^https?://([^/:?#]+)')
        if not host or not (host == 'bilibili.com' or host:match('%.bilibili%.com$')
            or host == 'b23.tv' or host:match('%.b23%.tv$')) then return end
        mp.set_property('file-local-options/curl-http-version', '1.1')
        mp.set_property('file-local-options/curl-max-request-size', '1MiB')
        mp.set_property('file-local-options/curl-connect-timeout', '4')
        mp.set_property('file-local-options/curl-max-retries', '1')
    end)
end

------------------------------------------------------------------ overlays
local chat_ov = mp.create_osd_overlay('ass-events')
chat_ov.res_x = 0
chat_ov.res_y = 720
local panel_ov = mp.create_osd_overlay('ass-events')
panel_ov.res_x = 0
panel_ov.res_y = 720

local feed = {}
local feed_shown = false
local panel_timer = nil
local web_panel = false

local function ass_escape(s)
    s = tostring(s or '')
    s = s:gsub('\\', '\\\226\129\160')   -- 反斜杠后面插一个不可见字符，防止被当成 ASS 标签
    s = s:gsub('{', '\\{')
    s = s:gsub('[\r\n]+', ' ')
    return s
end

local COLORS = {
    chat = '&H00FFFF&',    -- 黄色名字
    me = '&HFFFF00&',      -- 青色（自己）
    sys = '&HC8C8C8&',     -- 灰色通知
    error = '&H6B6BFF&',   -- 红色
}

local function render_feed()
    local now = mp.get_time()
    local timeout = tonumber(o.chat_timeout) or 10
    local max_lines = tonumber(o.chat_max_lines) or 7
    local keep = {}
    for _, e in ipairs(feed) do
        if now - e.t < timeout then keep[#keep + 1] = e end
    end
    while #keep > max_lines do table.remove(keep, 1) end
    feed = keep
    if #feed == 0 then
        if feed_shown then
            chat_ov:remove()
            feed_shown = false
        end
        return
    end
    local lines = {}
    for _, e in ipairs(feed) do lines[#lines + 1] = e.ass end
    local fs = tonumber(o.chat_font_size) or 26
    chat_ov.data = string.format('{\\an7\\fs%d\\bord2\\shad0\\1c&HFFFFFF&}', fs) .. table.concat(lines, '\\N')
    chat_ov:update()
    feed_shown = true
end

local fly_danmaku   -- defined below

local function add_feed(kind, from, text)
    if in_desktop and not from then return end
    local is_chat = (kind == 'chat' or kind == 'me') and from
    if is_chat and is_yes(o.chat_danmaku) then fly_danmaku(kind, from, text) end
    if in_desktop or (is_chat and web_panel and o.osd_chat == 'auto') then return end
    local color = COLORS[kind] or COLORS.sys
    local line
    if (kind == 'chat' or kind == 'me') and from then
        line = '{\\1c' .. color .. '}' .. ass_escape(from) .. '{\\1c&HFFFFFF&}：' .. ass_escape(text)
    else
        line = '{\\1c' .. color .. '}' .. ass_escape(text)
    end
    feed[#feed + 1] = { t = mp.get_time(), ass = line }
    render_feed()
end

mp.add_periodic_timer(1, render_feed)

---------------------------------------------------------- chat as danmaku
local dm_ov = mp.create_osd_overlay('ass-events')
local dm_list = {}
local dm_timer = nil
local DM_RES_Y = 720

local function text_width(text, fs)
    local w = 0
    for ch in text:gmatch('[%z\1-\127\194-\244][\128-\191]*') do
        if #ch > 1 then w = w + fs else w = w + fs * 0.56 end
    end
    return w
end

local function dm_geometry()
    local ow, oh = mp.get_osd_size()
    if not ow or not oh or oh <= 0 then ow, oh = 1280, 720 end
    local res_x = math.floor(DM_RES_Y * ow / oh)
    local margin = mp.get_property_number('video-margin-ratio-right', 0) or 0
    return res_x, math.floor(res_x * (1 - margin))
end

local function dm_render()
    local now = mp.get_time()
    local res_x, visible_w = dm_geometry()
    dm_ov.res_x = res_x
    dm_ov.res_y = DM_RES_Y
    local secs = tonumber(o.chat_danmaku_seconds) or 8
    local keep, parts = {}, {}
    for _, d in ipairs(dm_list) do
        local x = visible_w - (visible_w + d.w) * (now - d.t0) / secs
        if x > -d.w then
            keep[#keep + 1] = d
            d.x = x
            parts[#parts + 1] = string.format('{\\an7\\pos(%d,%d)\\fs%d\\bord2\\shad0\\1c%s}%s',
                math.floor(x), d.y, d.fs, d.color, d.ass)
        end
    end
    dm_list = keep
    if #dm_list == 0 then
        dm_ov:remove()
        if dm_timer then dm_timer:kill() end
        return
    end
    dm_ov.data = table.concat(parts, '\n')
    dm_ov:update()
end

fly_danmaku = function(kind, from, text)
    local fs = tonumber(o.chat_danmaku_size) or 34
    local shown = from .. '：' .. text
    local w = text_width(shown, fs)
    local lane_h = math.floor(fs * 1.3)
    local lanes = math.max(1, math.floor(DM_RES_Y * 0.4 / lane_h))
    local _, visible_w = dm_geometry()
    local busy = {}
    for _, d in ipairs(dm_list) do
        if d.x and d.x + d.w > visible_w - 30 then busy[d.lane] = true end
    end
    local lane = 0
    while busy[lane] and lane < lanes - 1 do lane = lane + 1 end
    dm_list[#dm_list + 1] = {
        t0 = mp.get_time(), w = w, fs = fs, lane = lane, y = 8 + lane * lane_h,
        color = kind == 'me' and '&HFFFF00&' or '&HFFFFFF&', ass = ass_escape(shown), x = visible_w,
    }
    if not dm_timer then
        dm_timer = mp.add_periodic_timer(1 / 30, dm_render)
    else
        dm_timer:resume()
    end
end

local function show_panel(title, lines, dur)
    if in_desktop then return end
    local fs = math.floor((tonumber(o.chat_font_size) or 26) * 0.85)
    local parts = { string.format('{\\an9\\fs%d\\bord2\\shad0}{\\b1}%s{\\b0}', fs, ass_escape(title)) }
    for _, l in ipairs(lines or {}) do parts[#parts + 1] = ass_escape(l) end
    panel_ov.data = table.concat(parts, '\\N')
    panel_ov:update()
    if panel_timer then panel_timer:kill() end
    panel_timer = mp.add_timeout(tonumber(dur) or 8, function() panel_ov:remove() end)
end

------------------------------------------------------- talking to companion
local companion_alive = false
local companion_ready = false

local function send(tbl)
    if not companion_alive then
        add_feed('error', nil, 'yiqikan 伴随程序没有运行（详情见脚本目录里的 yiqikan.log）')
        return
    end
    mp.commandv('script-message', 'yiqikan-in', utils.format_json(tbl))
end

local function on_json(handler)
    return function(text)
        local data = utils.parse_json(text or '')
        if type(data) == 'table' then handler(data) end
    end
end

mp.register_script_message('chat', on_json(function(d)
    add_feed(d.kind or 'sys', d.from, d.text or '')
end))

mp.register_script_message('panel', on_json(function(d)
    show_panel(d.title or '', d.lines, d.dur)
end))

mp.register_script_message('state', on_json(function(d)
    if d.panel ~= nil then web_panel = d.panel and true or false end
    if d.hello and not companion_ready then
        companion_ready = true
        add_feed('sys', nil, string.format('yiqikan 已就绪：按 %s 粘贴网址就能播放，%s 待播列表，%s 加入房间，/help 查看命令',
            o.key_chat, o.key_playlist, o.key_connect))
    end
end))

--------------------------------------------------------------- key bindings
local input_ok, input = pcall(require, 'mp.input')

local function open_chat()
    if not input_ok then
        add_feed('error', nil, '输入框需要 mpv 0.38 或更新版本')
        return
    end
    input.get({
        prompt = '网址 / 命令 / 聊天> ',
        submit = function(text)
            input.terminate()
            if text and text:match('%S') then send({ cmd = 'chat', text = text }) end
        end,
    })
end

local function key(name)
    return function() send({ cmd = 'key', name = name }) end
end

local function bind(keyname, name, fn)
    if keyname == nil or keyname == '' then keyname = nil end
    -- mpv registers a script message with the same name: without the prefix
    -- 'chat' and 'panel' would replace the messages from the companion above
    mp.add_key_binding(keyname, 'key-' .. name, fn)
end

if not in_desktop then
    bind(o.key_chat, 'chat', open_chat)
    bind(o.key_ready, 'ready', key('ready'))
    bind(o.key_status, 'status', key('status'))
    bind(o.key_playlist, 'playlist', key('playlist'))
    bind(o.key_connect, 'connect', key('connect'))
    bind(o.key_panel, 'panel', key('panel'))
end
mp.register_script_message('type', function(text)
    -- 供 input.conf 使用：例如  F1 script-message-to yiqikan type /ready
    if text and text ~= '' then send({ cmd = 'chat', text = text }) end
end)

------------------------------------------------------------ start companion
local function python_candidates()
    if o.python ~= '' and o.python ~= 'auto' then return { o.python } end
    if IS_WINDOWS then return { 'pythonw', 'pyw', 'python', 'py' } end
    return { 'python3', 'python' }
end

local function ensure_ipc()
    local ipc = mp.get_property('input-ipc-server', '') or ''
    if ipc ~= '' then return ipc end
    local pid = utils.getpid()
    if IS_WINDOWS then
        ipc = '\\\\.\\pipe\\yiqikan-' .. pid
    else
        ipc = '/tmp/yiqikan-' .. pid .. '.sock'
    end
    mp.set_property('input-ipc-server', ipc)
    return ipc
end

local shutting_down = false
local restarts = {}
mp.register_event('shutdown', function() shutting_down = true end)

local function start_companion(candidates, idx, recovering)
    if shutting_down then return end
    idx = idx or 1
    local py = candidates[idx]
    if not py then
        add_feed('error', nil, '找不到 Python。请安装 Python 3.8+，或在 yiqikan.conf 里写 python=python.exe 的完整路径')
        return
    end
    local ipc = ensure_ipc()
    local dir = mp.get_script_directory()
    local args = { py, '-u', utils.join_path(dir, 'yiqikan_companion.py'),
                   '--ipc', ipc, '--lua', SCRIPT, '--script-dir', dir }
    if conf_path then
        args[#args + 1] = '--conf'
        args[#args + 1] = conf_path
    end
    if recovering then args[#args + 1] = '--recover' end
    local started = mp.get_time()
    companion_alive = true
    msg.info('starting companion: ' .. py)
    mp.command_native_async({
        name = 'subprocess',
        args = args,
        playback_only = false,
        capture_stdout = true,
        capture_stderr = true,
    }, function(success, res, err)
        local was_ready = companion_ready
        companion_alive = false
        companion_ready = false
        res = res or {}
        if res.killed_by_us or shutting_down then return end
        -- Restart only the same trusted executable and keep mpv's current file.
        -- Initial configuration errors still follow the normal diagnostics below.
        if in_desktop and (was_ready or recovering) then
            local now = mp.get_time()
            while #restarts > 0 and now - restarts[1] > 120 do table.remove(restarts, 1) end
            if #restarts < 3 then
                restarts[#restarts + 1] = now
                msg.warn('desktop companion interrupted, reconnecting (' .. #restarts .. '/3)')
                mp.add_timeout(({0.35, 1, 3})[#restarts], function()
                    if not companion_alive then start_companion(candidates, idx, true) end
                end)
                return
            end
            msg.error('desktop companion restart limit reached')
            return
        end
        local quick = mp.get_time() - started < 5
        if quick and (res.error_string == 'init' or (res.status or 0) < 0) then
            -- 这个 Python 命令不存在，换下一个试
            msg.info(py .. ' not usable, trying next')
            start_companion(candidates, idx + 1)
            return
        end
        if res.status == 9009 then
            -- Windows 自带的 python 占位命令：其实没有安装 Python
            add_feed('error', nil, '这台电脑没有安装 Python。请到 python.org 安装 Python 3.8+（勾选 Add to PATH）')
            return
        end
        local tail = (res.stderr or ''):gsub('%s+$', '')
        tail = tail:match('([^\n]*)$') or ''
        msg.error('companion exited: status=' .. tostring(res.status) .. ' ' .. (res.stderr or err or ''))
        add_feed('error', nil, 'yiqikan 伴随程序退出了' .. (tail ~= '' and ('：' .. tail) or '') ..
            '（详情见 yiqikan.log）')
    end)
end

start_companion(python_candidates())
