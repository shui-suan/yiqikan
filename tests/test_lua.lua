package.path = './tests/?.lua;' .. package.path
CONF_PATH = os.tmpname()
if package.config:sub(1, 1) == '\\' and CONF_PATH:match('^\\[^\\]+$') and os.getenv('TEMP') then
    CONF_PATH = os.getenv('TEMP') .. CONF_PATH
end
local f = assert(io.open(CONF_PATH, 'w'))
f:write('\239\187\191# comment\nkey_ready = Alt+q\nchat_max_lines=2\nserver=1.2.3.4:8999\npython=auto\n')
f:close()
local H = require('lua_harness')
local c = H.calls
c.props['options/scripts'] = {}
dofile('scripts/yiqikan/main.lua')
local function check(cond, what) if not cond then error('FAIL: ' .. what) end print('ok  ' .. what) end
local WIN = package.config:sub(1, 1) == '\\'
check(c.props['input-ipc-server'] == (WIN and '\\\\.\\pipe\\yiqikan-4242' or '/tmp/yiqikan-4242.sock'), 'ipc path set')
check(#c.async == 1 and c.async[1].t.args[1] == (WIN and 'pythonw' or 'python3'), 'companion spawned with the first python name')
check(c.async[1].t.args[#c.async[1].t.args] == CONF_PATH, 'conf path passed')
check(c.bindings['key-ready'].key == 'Alt+q', 'config key override (with BOM line)')
check(c.bindings['key-chat'].key == 'ENTER', 'chat key default')
-- python3 missing -> retries python
c.async[1].cb(false, {status=-1, error_string='init'}, nil)
check(#c.async == 2 and c.async[2].t.args[1] == (WIN and 'pyw' or 'python'), 'falls back to next python')
-- chat message + escaping
c.msgs.chat('{"kind":"chat","from":"a{b","text":"hi\\\\N{\\\\b1}"}')
local ov = c.overlays[1]
check(ov.visible and ov.data:find('a\\{b', 1, true) ~= nil, 'chat drawn and braces escaped')
check(not ov.data:find('\\N{\\b1}', 1, true), 'injected ASS tags neutralised')
c.msgs.chat('{"kind":"sys","text":"two"}')
c.msgs.chat('{"kind":"error","text":"three"}')
local n = select(2, ov.data:gsub('\\N', ''))
check(n == 1, 'max lines respected (2 lines => 1 separator)')
-- expiry
H.set_clock(100); for _, t in ipairs(H.timers) do t() end
check(not ov.visible, 'feed expires')
-- panel
c.msgs.panel('{"title":"T","lines":["x","y"],"dur":3}')
check(c.overlays[2].visible and c.overlays[2].data:find('x\\Ny', 1, true), 'panel drawn')
-- chat input -> script-message
c.bindings['key-chat'].fn()
check(c.input and c.input.prompt, 'chat input opened')
c.input.submit('/ready')
local last = c.commands[#c.commands]
check(last[1] == 'script-message' and last[2] == 'yiqikan-in' and last[3]:find('/ready', 1, true), 'chat sent to companion')
check(c.input_closed, 'input closed after submit')
c.bindings['key-ready'].fn()
last = c.commands[#c.commands]
check(last[3]:find('"ready"', 1, true) ~= nil, 'ready key forwarded')
-- panel key + chat danmaku
check(c.bindings['key-panel'] and c.bindings['key-panel'].key == 'Alt+p', 'panel key bound')
c.bindings['key-panel'].fn()
check(c.commands[#c.commands][3]:find('"panel"', 1, true) ~= nil, 'panel key forwarded')
H.set_clock(200)
c.msgs.chat('{"kind":"chat","from":"B","text":"弹幕测试"}')
local dm = c.overlays[3]
for _, t in ipairs(H.timers) do t() end
check(dm.visible and dm.data:find('弹幕测试', 1, true) and dm.data:find('\\pos(', 1, true), 'chat flies as danmaku')
local x1 = tonumber(dm.data:match('\\pos%((%-?%d+),'))
H.set_clock(202); for _, t in ipairs(H.timers) do t() end
local x2 = tonumber(dm.data:match('\\pos%((%-?%d+),'))
check(x2 < x1, 'danmaku moves left (' .. x1 .. ' -> ' .. x2 .. ')')
H.set_clock(220); for _, t in ipairs(H.timers) do t() end
check(not dm.visible, 'danmaku leaves the screen')
-- with the web panel open, chat no longer duplicated in the OSD feed
c.msgs.state('{"panel":true}')
H.set_clock(300); for _, t in ipairs(H.timers) do t() end
c.msgs.chat('{"kind":"chat","from":"B","text":"only-in-panel"}')
check(not (c.overlays[1].visible and c.overlays[1].data:find('only-in-panel', 1, true)), 'osd chat hidden while panel open')
c.msgs.chat('{"kind":"sys","text":"notice-still-shown"}')
check(c.overlays[1].data:find('notice-still-shown', 1, true) ~= nil, 'notices still on OSD')
-- companion exits with error -> message, no respawn
c.async[2].cb(true, {status=1, stderr='Traceback\nConnectionError: boom\n'}, nil)
check(#c.async == 2 and c.overlays[1].data:find('boom', 1, true), 'exit reported with stderr tail')
-- Syncplay present -> inactive
local H2calls = c
for k in pairs(H2calls.bindings) do H2calls.bindings[k] = nil end
H2calls.async = {}
H2calls.props['options/scripts'] = {'C:\\Syncplay\\resources\\syncplayintf.lua'}
H2calls.props['input-ipc-server'] = ''
dofile('scripts/yiqikan/main.lua')
check(#H2calls.async == 0 and next(H2calls.bindings) == nil, 'stays inactive under Syncplay')
H2calls.props['options/scripts'] = {}
H2calls.props['input-ipc-server'] = '\\\\.\\pipe\\mpv-socket_1234'
dofile('scripts/yiqikan/main.lua')
check(#H2calls.async == 0, 'stays inactive with Syncplay pipe name')
-- Desktop recovery uses only the interpreter that had successfully registered.
local function desktop()
    c.opts['yiqikan-desktop'] = 'yes'
    c.opts['yiqikan-bili-tune'] = 'yes'
    c.props['input-ipc-server'] = ''
    c.props['option-info/curl-http-version'] = {}
    c.async, c.timeouts = {}, {}
    dofile('scripts/yiqikan/main.lua')
    c.msgs.state('{"hello":true}')
end
desktop()
local first = c.async[1].t.args[1]
for i, delay in ipairs({0.35, 1, 3}) do
    c.async[i].cb(true, {status=1}, nil)
    check(#c.async == i and c.timeouts[i].delay == delay, 'retry waits ' .. delay .. ' seconds')
    c.timeouts[i].fire()
    local args = c.async[i+1].t.args
    check(args[1] == first and args[#args] == '--recover', 'reuse interpreter with recovery flag')
end
c.async[4].cb(true, {status=1}, nil)
check(#c.timeouts == 3 and #c.async == 4, 'stops after three crashes in 120 seconds')
desktop()
c.async[1].cb(true, {status=1}, nil)
c.events.shutdown()
c.timeouts[1].fire()
check(#c.async == 1, 'shutdown prevents a delayed restart')
desktop()
c.async[1].cb(true, {status=1, killed_by_us=true}, nil)
check(#c.timeouts == 0, 'deliberately stopped child never restarts')
c.props.path = 'https://bilibili.com.example.invalid/video/demo'
c.hooks.on_load()
check(c.props['file-local-options/curl-http-version'] == nil, 'unrelated domains keep their network settings')
c.props.path = 'https://www.bilibili.com/video/demo'
c.hooks.on_load()
check(c.props['file-local-options/curl-http-version'] == '1.1' and
      c.props['file-local-options/curl-max-request-size'] == '1MiB', 'Bilibili options are per file')
local key = 'user-data/mpv/ytdl/json-subprocess-result/'
local flag = 'metadata/by-key/ytdl_is_live'
c.props[key .. 'status'] = 0
c.props[key .. 'stdout'] = '{"is_live":true,"url":"private"}'
c.props.path = 'https://www.youtube.com.invalid/watch?v=abcdefghijk'
c.hooks.on_preloaded()
check(c.props[flag] == nil, 'unrelated sites cannot inherit extractor metadata')
c.props.path = 'https://www.youtube.com/watch?v=abcdefghijk'
c.hooks.on_preloaded()
check(c.props[flag] == 'true', 'YouTube split tracks get only the live flag')
c.props[flag] = nil
c.props[key .. 'stdout'] = '{"is_live":false}'
c.hooks.on_preloaded()
check(c.props[flag] == 'false', 'YouTube archived livestream stays seekable')
os.remove(CONF_PATH)
CONF_PATH = nil
dofile('tests/test_watch_cache.lua')
print('all lua tests passed')
