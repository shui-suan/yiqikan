-- Production allowlists, independent of the loopback integration fixture.
local module = dofile('scripts/yiqikan/watch_cache.lua')
local page = 'https://www.bilibili.com/video/BV17Ky6zqETA/'
local part = page..'?p=2'
local cdn = 'https://abc.bilivideo.com/f.m4s?deadline=1234'
local function stream(url)
    return ('edl://!new_stream;!no_clip;!no_chapters;!delay_open,media_type=video,w=640;'..
            '!track_meta,title=%%3%%abc;%%%d%%%s,length=15;!global_tags,title=%%4%%demo'):format(#url,url)
end
local props, hooks, events, timers, clock = {}, {}, {}, {}, 5
local function get(k, d) if props[k] == nil then return d else return props[k] end end
local function set(k,v) props[k]=v; return true end
module.install({
    get_property=get, get_property_native=get, get_property_number=get,
    set_property=set, set_property_native=set, get_time=function() return clock end,
    add_hook=function(n, _, cb) hooks[n]=cb end, register_event=function(n, cb) events[n]=cb end,
    observe_property=function() end, add_timeout=function(_, f)
        local timer = {fire=f, kill=function(self) self.fire=nil end}
        timers[#timers+1]=timer
        return timer
    end
})
local function open(p, options)
    props = {path=p, ['stream-open-filename']=p, ['playlist-pos']=0, ['playlist/0/id']=15,
             ['script-opts']={['yiqikan-watch-cache']='use'}, ytdl=true}
    for k,v in pairs(options or {}) do props[k]=v end
    hooks.on_load()
    return props['stream-open-filename']
end
local function store(p, options)
    open(p)
    props['file-format']='multi/edl'
    props.seekable, props.duration=true, 20
    props['http-header-fields']={'Referer: https://www.bilibili.com/'}
    props['stream-open-filename']=stream(cdn)
    for k,v in pairs(options or {}) do props[k]=v end
    events['playback-restart']()
    events['end-file']({reason='stop'})
    open('other.mkv')
end
store(page)
assert(open(part) == part)
assert(open(page) == stream(cdn) and props['user-data/yiqikan-cache-hit']==15)
hooks.on_load_fail()
assert(props['stream-open-filename']==page and props['user-data/yiqikan-cache-hit']==-1)
open(part)
assert(open(page)==page)
store(part)
assert(open(part) == stream(cdn))
assert(open(part) == part)
for _,p in ipairs({'https://live.bilibili.com/1',page..'?token=abc',
        'https://www.bilibili.com.evil.invalid/video/BV17Ky6zqETA/', 'file:///local', 'https://b23.tv/short'}) do
    store(p)
    assert(open(p)==p)
end
for _,settings in ipairs({
    {cookies=true}, {['cookies-file']='account.txt'}, {['ytdl-raw-options']={proxy='local'}},
    {['http-header-fields']={'Authorization: private'}}, {['http-header-fields']={'Referer: https://other.invalid/'}},
    {['track-list']={{type='sub'}}}, {chapters=1}, {duration=0}, {seekable=false},
    {['stream-open-filename']=stream('file:///local')},
    {['stream-open-filename']=stream('https://a.bilivideo.com.invalid/seg')},
    {['stream-open-filename']=stream(cdn)..';file://bad'},
    {['stream-open-filename']=stream(cdn)..string.rep('x',128*1024)}
}) do
    store(page,settings)
    assert(open(page)==page)
end
store(page)
assert(open(page,{['script-opts']={}})==page)
assert(open(page,{['ytdl-format']='other'})==page)
store(page)
clock=clock+91
assert(open(page)==page)
store(page)
timers[#timers].fire()
assert(open(page)==page)
for p=1,5 do store(page..'?p='..p) end
assert(open(page..'?p=1')==page..'?p=1')
assert(open(page..'?p=5')==stream(cdn))
print('ok  watch cache scope, origin, reuse, size, expiry and invalidation')
