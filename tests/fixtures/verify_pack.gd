extends SceneTree

func _initialize():
    call_deferred("verify")

func read_json(path):
    return JSON.parse_string(FileAccess.get_file_as_string(path))

func require(ok, message):
    if not ok:
        push_error(message)
        quit(1)
        return false
    return true

func verify():
    var count = 0
    var pack = read_json("res://manifest.json")
    for item in pack.assets:
        var doc = read_json("res://" + item.descriptor)
        var actor = load("res://" + item.scene).instantiate()
        root.add_child(actor)
        var player = actor.get_node("AnimationPlayer")
        var sprite = actor.get_node("Sprite2D")
        if not require(sprite.texture.resource_path == "res://" + item.image, "texture"): return
        for clip in doc.clips:
            var animation = player.get_animation(clip.name)
            if not require(is_equal_approx(animation.length, clip.durationMs/1000.0), "duration"): return
            if not require((animation.loop_mode == Animation.LOOP_LINEAR) == (clip.repeats == 0), "loop"): return
            player.stop()
            player.play(clip.name)
            player.advance(0)
            var previous = 0.0
            for i in range(clip.cells.size()):
                var f = doc.frames[int(clip.cells[i])]
                var r = f.frame
                var t = (clip.startMs[i] + f.durationMs/2.0)/1000.0
                player.advance(t-previous)
                previous = t
                if not require(sprite.region_rect == Rect2(r.x,r.y,r.w,r.h), "frame %s %s" % [clip.name,i]): return
                if not require(sprite.offset.is_equal_approx(-Vector2(f.pivot.x*r.w,f.pivot.y*r.h)), "pivot"): return
                count += 1
            player.advance(animation.length-previous+0.0001)
            if not require(player.is_playing() == (clip.repeats == 0), "end of clip " + clip.name): return
        actor.free()
    print("ASEPRITE_PACK_OK Godot ", Engine.get_version_info().string, " frames=", count)
    quit()
