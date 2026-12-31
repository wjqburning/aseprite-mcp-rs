using UnityEngine;
using UnityEngine.Playables;
using UnityEngine.Animations;
using UnityEditor;
using System;
public static class PackPlayback {
    public static void Verify() {
        // A second editor process must be able to play the persisted clips.
        int count=0;
        void Play(string id,int index,int first,int[] durations) {
            string path="Assets/Pack/Generated/"+id+"_";
            var clip=AssetDatabase.LoadAssetAtPath<AnimationClip>(path+index+".anim");
            var actor = new GameObject("Actor",typeof(Animator),typeof(SpriteRenderer));
            var graph=PlayableGraph.Create("Playback");
            try {
                graph.SetTimeUpdateMode(DirectorUpdateMode.Manual);
                var player=AnimationClipPlayable.Create(graph,clip);
                var output=AnimationPlayableOutput.Create(graph,"Clip",actor.GetComponent<Animator>());
                output.SetSourcePlayable(player);
                graph.Play();
                graph.Evaluate(0);
                float previous=0;
                for(int i=0;i<durations.Length;i++) {
                    float half=durations[i]/2000f;
                    graph.Evaluate(previous+half);
                    previous=half;
                    var expected=AssetDatabase.LoadAssetAtPath<Sprite>(path+(first+i)+".asset");
                    var actual=actor.GetComponent<SpriteRenderer>().sprite;
                    if(!expected || !expected.texture || actual!=expected) throw new Exception($"PLAY_ERROR {id} clip={index} frame={i} actual={actual?.name} expected={expected?.name}");
                    count++;
                }
            } finally { graph.Destroy(); UnityEngine.Object.DestroyImmediate(actor); }
        }
        Play("sprite_00",0,0,new[]{100,180});
        Play("sprite_00",1,2,new[]{100,100});
        Play("sprite_00",2,6,new[]{100,180});
        Play("sprite_01",0,0,new[]{100,100,100,100,100,100});
        if (count != 12) throw new Exception("Incomplete clip playback");
        Selection.activeObject=AssetDatabase.LoadAssetAtPath<TextAsset>("Assets/Wide/manifest.json");
        AsepritePackImporter.Selected();
        var last=AssetDatabase.LoadAssetAtPath<Sprite>("Assets/Wide/Generated/sprite_00_7.asset");
        if (!last || !last.texture || last.texture.width!=6147 || last.texture.height!=12 ||
            last.rect!=new Rect(2049,0,2049,4))
            throw new Exception("Incorrect automatic Unity layout");
        Debug.Log($"PLAY_OK Unity {Application.unityVersion} clips=4 samples={count} wide=6147x12");
    }
}
