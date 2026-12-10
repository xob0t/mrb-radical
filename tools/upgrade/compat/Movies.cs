// MovieTexture, which Unity 2020.1 removed, played through a VideoPlayer.
//
// The Menu scene's SplashScreen plays the two splash logos (Splash_Devolver, LECARTEL; Ogg Theora) as MovieTextures:
// it shows movies[i] in a RawImage, gives the movie's audioClip to its AudioSource, calls Play() and waits for the
// movie's duration. The upgrade keeps that code and changes three things:
//   - the field's type MovieTexture[] becomes Texture[] (code pass, retarget.json);
//   - each movie becomes a RenderTexture asset of the video's size, named after it, which the scene now references,
//     and the video itself goes to Resources/MrbMovies/<name> as a VideoClip (project rule rules/movies.py);
//   - Play(), duration and audioClip on a movie go to the methods below (code pass).
// A VideoPlayer, prepared before the first scene, renders the clip into the RenderTexture the RawImage shows. Its sound goes through an AudioSource of
// its own, so the AudioListener's volume applies to it as to the game's other sounds; audioClip answers null, so the
// game's own AudioSource.Play() of it plays nothing, as the game expects of a movie without sound.
using UnityEngine;
using UnityEngine.Video;

namespace MrbCompat
{
    public static class Movies
    {
        public const string Folder = "MrbMovies";

        // A MovieTexture played at once; a VideoPlayer first prepares its decoder. Each clip's player is made and
        // prepared before the first scene loads, so Play() starts at once, as the game's timing expects.
        static readonly System.Collections.Generic.Dictionary<string, VideoPlayer> players =
            new System.Collections.Generic.Dictionary<string, VideoPlayer>();

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]
        static void Preload()
        {
            foreach (var clip in Resources.LoadAll<VideoClip>(Folder)) Player(clip);
        }

        static VideoPlayer Player(VideoClip clip)
        {
            if (players.TryGetValue(clip.name, out var existing) && existing != null) return existing;
            var go = new GameObject("MrbMovie " + clip.name);
            Object.DontDestroyOnLoad(go);
            var audio = go.AddComponent<AudioSource>();
            audio.playOnAwake = false;
            var player = go.AddComponent<VideoPlayer>();
            player.playOnAwake = false;
            player.source = VideoSource.VideoClip;
            player.clip = clip;
            player.isLooping = false;
            player.renderMode = VideoRenderMode.RenderTexture;
            player.waitForFirstFrame = true;
            player.audioOutputMode = VideoAudioOutputMode.AudioSource;
            player.controlledAudioTrackCount = clip.audioTrackCount;
            for (ushort i = 0; i < clip.audioTrackCount; i++) player.SetTargetAudioSource(i, audio);
            player.loopPointReached += p => { p.Stop(); p.gameObject.SetActive(false); };
            player.errorReceived += (p, message) => Debug.LogWarning($"MRB_MOVIE {p.clip.name}: {message}");
            player.prepareCompleted += p => Debug.Log($"MRB_MOVIE prepared {p.clip.name} {p.width}x{p.height} {p.length:F2} s");
            player.Prepare();
            players[clip.name] = player;
            return player;
        }

        static VideoClip Clip(Texture movie) => movie == null ? null : Resources.Load<VideoClip>(Folder + "/" + movie.name);

        public static void Play(Texture movie)
        {
            var rt = movie as RenderTexture;
            var clip = Clip(movie);
            if (rt == null || clip == null)
            {
                Debug.LogWarning($"MRB_MOVIE no clip for {(movie == null ? "null" : movie.name)}");
                return;
            }
            var player = Player(clip);
            player.gameObject.SetActive(true);
            Clear(rt);
            player.targetTexture = rt;
            player.time = 0;
            player.Play();
            Debug.Log($"MRB_MOVIE play {clip.name} prepared={player.isPrepared} into {rt.width}x{rt.height}");
        }

        public static float Duration(Texture movie)
        {
            var clip = Clip(movie);
            return clip == null ? 0f : (float)clip.length;
        }

        public static AudioClip AudioClip(Texture movie) => null;

        public static bool IsPlaying(Texture movie) =>
            movie != null && players.TryGetValue(movie.name, out var p) && p != null && p.isPlaying;

        public static void Stop(Texture movie)
        {
            if (movie != null && players.TryGetValue(movie.name, out var p) && p != null) p.Stop();
        }

        static void Clear(RenderTexture rt)
        {
            var previous = RenderTexture.active;
            RenderTexture.active = rt;
            GL.Clear(true, true, Color.black);
            RenderTexture.active = previous;
        }
    }
}
