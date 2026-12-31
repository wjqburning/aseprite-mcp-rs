// Copy this file once to Assets/Editor/AsepritePackImporter.cs in Unity 6.
// Select the pack's manifest.json and choose Assets > Import Aseprite Pack.
using System;
using System.Collections.Generic;
using System.IO;
using UnityEditor;
using UnityEngine;

public static class AsepritePackImporter
{
    [Serializable] class Pack { public int schemaVersion; public string engine; public Asset[] assets; }
    [Serializable] class Asset { public string id, descriptor, image; }
    [Serializable] class Sheet { public Frame[] frames; public Clip[] clips; }
    [Serializable] class Frame { public Box frame; public Point pivot; public int durationMs; }
    [Serializable] class Point { public float x, y; }
    [Serializable] class Box { public int x, y, w, h; }
    [Serializable] class Clip { public string name; public int[] cells, startMs; public int durationMs, repeats; }

    [MenuItem("Assets/Import Aseprite Pack")]
    public static void Selected() { Import(AssetDatabase.GetAssetPath(Selection.activeObject)); }

    // Batch mode uses an isolated project so verification never modifies an existing scene.
    public static void Verify() { Import("Assets/Pack/manifest.json"); }

    static void Check(bool condition, string message)
    {
        if (!condition) throw new InvalidDataException(message);
    }

    static void Import(string path)
    {
        Check(path.StartsWith("Assets/", StringComparison.Ordinal) && path.EndsWith("/manifest.json"),
              "Select manifest.json under Assets");
        var pack = JsonUtility.FromJson<Pack>(File.ReadAllText(path));
        Check(pack.schemaVersion == 1 && pack.engine == "unity" && pack.assets.Length > 0, "Wrong pack format");
        string root = path.Substring(0, path.LastIndexOf('/'));
        string output = root + "/Generated";
        Check(!Directory.Exists(output) && !File.Exists(output) && !File.Exists(output + ".meta"), "Generated already exists");
        var sheets = new Sheet[pack.assets.Length];
        for (int i=0; i<pack.assets.Length; i++)
        {
            var entry = pack.assets[i];
            string id = "sprite_" + i.ToString("D2");
            Check(entry.id == id && entry.image == id+".png" && entry.descriptor == id+".json", "Unexpected path");
            Check(File.Exists(root+"/"+entry.image), "Missing atlas " + entry.image);
            var sheet = JsonUtility.FromJson<Sheet>(File.ReadAllText(root+"/"+entry.descriptor));
            Check(sheet?.frames?.Length > 0 && sheet.clips?.Length > 0, "Empty sheet " + entry.descriptor);
            sheets[i] = sheet;
        }
        string folder = AssetDatabase.CreateFolder(root, "Generated");
        Check(!string.IsNullOrEmpty(folder), "Cannot create output folder");
        try
        {
            Check(AssetDatabase.GUIDToAssetPath(folder) == output, "Generated already exists");
            int samples = 0;
            for (int i=0; i<pack.assets.Length; i++)
            {
                var entry = pack.assets[i];
                string id = entry.id;
                var sheet = sheets[i];
                // Never reconfigure the source importer. Only this new folder
                // owns the texture settings, including on partial failure.
                string image = output+"/"+entry.image;
                File.Copy(root+"/"+entry.image, image);
                AssetDatabase.ImportAsset(image, ImportAssetOptions.ForceSynchronousImport);
                var importer = (TextureImporter)AssetImporter.GetAtPath(image);
                Check(importer != null, $"Cannot import atlas {image} as a texture");
                importer.GetSourceTextureWidthAndHeight(out int width, out int height);
                int limit = Math.Min(SystemInfo.maxTextureSize, 16384);
                Check(width > 0 && height > 0 && width <= limit && height <= limit,
                      $"Atlas {image} is {width}x{height}, device limit {limit}. Export again with automatic columns.");
                importer.textureType = TextureImporterType.Default;
                importer.npotScale = TextureImporterNPOTScale.None;
                importer.mipmapEnabled = false;
                importer.filterMode = FilterMode.Point;
                importer.textureCompression = TextureImporterCompression.Uncompressed;
                importer.maxTextureSize = limit;
                importer.SaveAndReimport();
                var texture = AssetDatabase.LoadAssetAtPath<Texture2D>(image);
                Check(texture != null, $"Unity failed to load {image} ({width}x{height})");
                Check(texture.width == width && texture.height == height, $"Atlas {image} was resized");
                var sprites = new Sprite[sheet.frames.Length];
                for (int n=0; n<sprites.Length; n++)
                {
                    var f = sheet.frames[n];
                    var b = f.frame;
                    var rect = new Rect(b.x, texture.height-b.y-b.h, b.w, b.h);
                    var pivot = new Vector2(f.pivot.x, 1f-f.pivot.y);
                    var sprite = Sprite.Create(texture, rect, pivot, 1f, 0, SpriteMeshType.FullRect);
                    sprite.name = id + "_" + n;
                    AssetDatabase.CreateAsset(sprite, output+"/"+sprite.name+".asset");
                    Check(sprite.rect == rect && (sprite.pivot-Vector2.Scale(pivot,rect.size)).sqrMagnitude < 0.0001f,
                          "Wrong region or pivot");
                    sprites[n] = sprite;
                }
                for (int j=0; j<sheet.clips.Length; j++)
                    samples += BuildClip(output+"/"+id+"_"+j+".anim", sheet.clips[j], sprites, sheet.frames);
            }
            Debug.Log($"ASEPRITE_PACK_OK Unity {Application.unityVersion} assets={pack.assets.Length} samples={samples}");
        }
        catch
        {
            string owned = AssetDatabase.GUIDToAssetPath(folder);
            if (string.IsNullOrEmpty(owned) || !AssetDatabase.DeleteAsset(owned))
                Debug.LogError("Failed to remove partial import " + folder);
            throw;
        }
    }

    static int BuildClip(string path, Clip c, Sprite[] sprites, Frame[] frames)
    {
        var keys = new List<ObjectReferenceKeyframe>();
        int elapsed = 0;
        for (int i=0; i<c.cells.Length; i++)
        {
            Check(c.startMs[i]==elapsed, "Invalid start time");
            int cell = c.cells[i];
            keys.Add(new ObjectReferenceKeyframe {time=elapsed/1000f, value=sprites[cell]});
            elapsed += frames[cell].durationMs;
        }
        Check(elapsed==c.durationMs && keys.Count>0, "Invalid clip duration");
        int last = c.cells[c.cells.Length-1];
        // Unity holds an object reference for one sample past its last key.
        if (frames[last].durationMs>1)
            keys.Add(new ObjectReferenceKeyframe {time=(elapsed-1)/1000f, value=sprites[last]});
        var clip = new AnimationClip {name=c.name, frameRate=1000f};
        var binding = EditorCurveBinding.PPtrCurve("",typeof(SpriteRenderer),"m_Sprite");
        AnimationUtility.SetObjectReferenceCurve(clip,binding,keys.ToArray());
        var settings = AnimationUtility.GetAnimationClipSettings(clip);
        settings.loopTime = c.repeats==0;
        AnimationUtility.SetAnimationClipSettings(clip,settings);
        AssetDatabase.CreateAsset(clip,path);
        Check(Mathf.Abs(clip.length-elapsed/1000f)<0.0011f && clip.isLooping==(c.repeats==0), "Length or loop mismatch");
        // Unity 6 needs an Animator to sample the sprite reference on a non-legacy clip.
        var actor = new GameObject("Check",typeof(SpriteRenderer),typeof(Animator));
        try
        {
            var renderer = actor.GetComponent<SpriteRenderer>();
            for (int i=0; i<c.cells.Length; i++)
            {
                int n = c.cells[i];
                clip.SampleAnimation(actor,(c.startMs[i]+0.5f*frames[n].durationMs)/1000f);
                Check(renderer.sprite==sprites[n],
                      $"Wrong frame in {c.name} at {c.startMs[i]} ms, expected {sprites[n].name}, got {renderer.sprite?.name ?? "null"}");
            }
            return c.cells.Length;
        }
        finally { UnityEngine.Object.DestroyImmediate(actor); }
    }
}
