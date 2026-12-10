// MovieTexture, which Unity 2020.1 removed, played through a VideoPlayer.
//
// The Menu scene's SplashScreen plays the two splash logos (Splash_Devolver, LECARTEL; Ogg Theora) as MovieTextures:
// it shows movies[i] in a RawImage, gives the movie's audioClip to its AudioSource, calls Play() and waits for the
// movie's duration. The upgrade keeps that code and changes three things:
//   - the field's type MovieTexture[] becomes Texture[] (code pass, retarget.json);
//   - each movie becomes a RenderTexture asset of the video's size, named after it, which the scene now references,
//     and the video itself goes to Resources/MrbMovies/<name> as a VideoClip (project rule rules/movies.py);
//   - Play(), duration and audioClip on a movie go to the methods below (code pass).
// A VideoPlayer renders the clip into the RenderTexture the RawImage shows. Its sound goes through an AudioSource of
// its own, so the AudioListener's volume applies to it as to the game's other sounds; audioClip answers null, so the
// game's own AudioSource.Play() of it plays nothing, as the game expects of a movie without sound.
using UnityEngine;
using UnityEngine.Video;

namespace MrbCompat
{
    public static class Movies
    {
        public const string Folder = "MrbMovies";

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
            var go = new GameObject("MrbMovie " + movie.name);
            Object.DontDestroyOnLoad(go);
            var audio = go.AddComponent<AudioSource>();
            audio.playOnAwake = false;
            var player = go.AddComponent<VideoPlayer>();
            player.playOnAwake = false;
            player.source = VideoSource.VideoClip;
            player.clip = clip;
            player.isLooping = false;
            player.renderMode = VideoRenderMode.RenderTexture;
            player.targetTexture = rt;
            player.waitForFirstFrame = true;
            player.audioOutputMode = VideoAudioOutputMode.AudioSource;
            player.controlledAudioTrackCount = clip.audioTrackCount;
            for (ushort i = 0; i < clip.audioTrackCount; i++) player.SetTargetAudioSource(i, audio);
            player.loopPointReached += p => Object.Destroy(p.gameObject);
            Clear(rt);
            player.Play();
        }

        public static float Duration(Texture movie)
        {
            var clip = Clip(movie);
            return clip == null ? 0f : (float)clip.length;
        }

        public static AudioClip AudioClip(Texture movie) => null;

        public static bool IsPlaying(Texture movie)
        {
            var go = movie == null ? null : GameObject.Find("MrbMovie " + movie.name);
            return go != null && go.GetComponent<VideoPlayer>().isPlaying;
        }

        public static void Stop(Texture movie)
        {
            var go = movie == null ? null : GameObject.Find("MrbMovie " + movie.name);
            if (go != null) Object.Destroy(go);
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
