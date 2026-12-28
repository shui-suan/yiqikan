using System;
using System.Collections.Generic;
using System.IO;
using System.Text.RegularExpressions;
using System.Threading.Tasks;

namespace Yiqikan
{
    // The dialog filters and the native drop checks use the same extension lists.
    static class LocalMedia
    {
        public const string Audio = "*.mka;*.flac;*.aac;*.ac3;*.opus;*.wav;*.mp3;*.ogg;*.m4a;*.dts;*.eac3;*.wma";
        public const string Playlist = "*.m3u;*.m3u8";
        static readonly string[] AudioTypes = Audio.Split(';'), PlaylistTypes = Playlist.Split(';');

        public static bool NativeRequest(string type)
        {
            return type == "window.open_audio" || type == "window.open_playlist" || type == "control.screenshot";
        }

        public static string Kind(string path)
        {
            var ext = "*" + Path.GetExtension(path).ToLowerInvariant();
            if (Array.IndexOf(AudioTypes, ext) >= 0) return "audio";
            if (Array.IndexOf(PlaylistTypes, ext) >= 0) return "playlist";
            return null;
        }

        // Call only after checking every path with Native.LocalAttributes.
        // A room drop must never forward a playlist or sidecar to room.add_files.
        public static string Route(IList<string> files, string mode, bool video)
        {
            string wanted = mode == "audio" || mode == "playlist" ? mode : null;
            foreach (var path in files)
            {
                string kind = Kind(path);
                if (kind == null) continue;
                if (files.Count != 1 || (wanted != null && kind != wanted) || mode == "subtitle")
                    throw new AppError("BAD_REQUEST", "请单独选择一份音轨或播放列表");
                // With no active film, keep ordinary audio playback and personal enqueue.
                if (kind == "audio" && !video && (mode == "play" || mode == "queue")) return null;
                return kind;
            }
            if (wanted != null) throw new AppError("BAD_REQUEST", "请选择一份支持的本机文件");
            return null;
        }

        // Neither bridge diagnostics nor unrecognized response fields belong in a WebView or log.
        public static async Task<object> Request(string kind, string path,
            Func<string, Dictionary<string, object>, Task<object>> request, object entry = null)
        {
            try
            {
                if (kind == "audio")
                {
                    if (!(entry is int && (int)entry > 0 || entry is long && (long)entry > 0))
                        throw new AppError("STALE_MEDIA", "请重新选择当前影片的音轨");
                    await request("control.audio_file", Json.Obj("path", path, "entry", entry));
                    return Json.Obj("audio", true);
                }
                if (kind == "playlist")
                {
                    var reply = await request("queue.import_playlist", Json.Obj("path", path));
                    var result = MainWindow.FolderResult(Json.Dict(reply));
                    result["playlist"] = true;
                    return result;
                }
                if (kind != "screenshot") throw new AppError("BAD_REQUEST", "未知文件操作");
                var data = Json.Dict(await request("control.screenshot", Json.Obj()));
                var name = Json.Str(data, "filename");
                if (name == null || !Regex.IsMatch(name, @"\AYiqikan-[0-9]{8}-[0-9]{6}-[0-9a-f]{12}\.png\z"))
                    throw new AppError("SCREENSHOT_FAILED", "无法确认截图文件名");
                return Json.Obj("filename", name);
            }
            catch (BridgeFailure e)
            {
                switch (Json.Str(e.Error, "code"))
                {
                    case "HLS_PLAYLIST": throw new AppError("HLS_PLAYLIST", "不能将 HLS 流媒体清单导入我的片单");
                    case "INVALID_PLAYLIST": throw new AppError("INVALID_PLAYLIST", "播放列表无效或没有可导入的影片");
                    case "PLAYLIST_TOO_LARGE": throw new AppError("PLAYLIST_TOO_LARGE", "播放列表太大，请拆分后再导入");
                    case "NO_VIDEO": throw new AppError("NO_VIDEO", "请先打开一部影片");
                    case "PLAYER_UNAVAILABLE": throw new AppError("PLAYER_UNAVAILABLE", "播放器还没准备好，请稍等");
                    case "PLAYER_UNSUPPORTED": throw new AppError("PLAYER_UNSUPPORTED", "当前播放器不支持这项操作");
                    case "STALE_MEDIA": throw new AppError("STALE_MEDIA", "影片已切换，请重新选择");
                    case "UNSUPPORTED": throw new AppError("UNSUPPORTED", "当前播放器不支持这项操作");
                    case "SCREENSHOT_FAILED": throw new AppError("SCREENSHOT_FAILED", "截图保存失败，请检查写入权限");
                    case "AUDIO_FAILED": throw new AppError("AUDIO_FAILED", "播放器未能加载这份音轨");
                    case "BAD_REQUEST": throw new AppError("BAD_REQUEST", "请检查所选文件和格式");
                    case "BUSY": throw new AppError("BUSY", "播放器正忙，请稍后再试");
                    case "TIMEOUT": throw new AppError("TIMEOUT", "读取超时，请尝试较小的播放列表");
                    default: throw new AppError("MEDIA_FAILED", "本机文件操作失败，请重试");
                }
            }
        }
    }
}
