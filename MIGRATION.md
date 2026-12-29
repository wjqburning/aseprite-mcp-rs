# Migrating from 0.6 to 0.7 · 工具迁移

Use the first column as the new MCP tool name. For grouped calls, use the short name in the second column as `operation.kind`. Each line in the third column matches the corresponding kind. Only fields shared by every variant stay at the top level. Check [tools.json](tools.json) for each schema. Flat calls have no `operation` wrapper. Refresh cached tools and update client permissions along with the server and six skills. Removed names have no aliases.

第一列是新的 MCP 工具名。分组调用把第二列的短名放进 `operation.kind`，与第三列的旧名逐行对应。各操作共用的参数留在外层，其他参数放进 `operation`。平铺调用不加 `operation`。请同步更新脚本、权限、服务和 6 个技能，刷新工具缓存。已移除的旧名没有兼容别名。

For example, `create_sprite` only needs a source sprite when duplicating. Pass it as `operation.sprite` for `kind=duplicate`. Likewise, `edit_selection` takes `operation.save` only for `kind=transform`.

例如，`create_sprite` 仅在复制时需要源画布，使用 `kind=duplicate` 时传 `operation.sprite`。同样，`edit_selection` 仅在 `kind=transform` 中接受 `operation.save`。

## Example · 示例

A batch pixel edit now calls `draw`. The file and backend stay at the top level. 批处理绘制像素改用 `draw`，文件和后端参数保留在外层。

```json
{"name":"draw","arguments":{"backend":"batch","sprite":"demo.aseprite","operation":{"kind":"pixels","pixels":[{"x":1,"y":2,"color":"#ff0044"}]}}}
```

Inside `apply_batch`, use `tool.kind` as the step ID. The 25 previous IDs now map to 27 because anchor and event reads are separate from edits.

在 `apply_batch` 中，步骤名写成“工具名.操作名”。锚点和事件各自拆成查询与编辑两种步骤，原来的 25 个步骤名对应现在的 27 个。

```json
{"name":"apply_batch","arguments":{"backend":"batch","sprite":"demo.aseprite","operations":[{"tool":"draw.pixels","args":{"pixels":[{"x":1,"y":2,"color":"#ff0044"}]}}]}}
```

## Lookup · 对照表

Parentheses show accepted `action` values where a tool was split. For `tilemap` and `properties`, supply `action` explicitly, including `get`. A GIF or clipboard image with `file` goes to `export_assets`. When changing view options, use `configure_editor`. The `filter` kind in `edit_colors` accepts the eight listed filters. Other menu commands require `run_command`.

括号内列出拆分后可用的 `action`。`tilemap` 和 `properties` 需要显式传入 `action`，读取时填 `get`。指定 `file` 保存 GIF 或剪贴板图片时请用 `export_assets`。修改视图参数用 `configure_editor`。`edit_colors` 的 `filter` 操作限于列出的 8 种滤镜，其他菜单命令走 `run_command`。

| Tool · 工具 | operation.kind · 操作 | 0.6 name · 旧名称 |
| --- | --- | --- |
| `get_status` | Flat · 平铺 | `status` |
| `prepare_editor` | `install_bridge`<br>`launch` | `install_extension`<br>`launch_aseprite` |
| `read_reference` | `commands`<br>`lua_api`<br>`preferences` | `list_commands`<br>`api_docs`<br>`list_preferences` |
| `run_lua` | Flat · 平铺 | `run_lua` |
| `run_command` | Flat · 平铺 | `run_command` |
| `run_cli` | Flat · 平铺 | `cli` |
| `inspect_editor` | `state`<br>`sprites`<br>`events`<br>`preference` | `app_state`<br>`list_sprites`<br>`recent_events`<br>`preferences` (get) |
| `configure_editor` | `active`<br>`view` | `set_active`<br>`view_settings` (edit · 修改) |
| `set_preference` | Flat · 平铺 | `preferences` (set) |
| `undo_redo` | Flat · 平铺 | `undo_redo` |
| `show_dialog` | Flat · 平铺 | `ask_user` |
| `read_clipboard` | Flat · 平铺 | `clipboard` (info, get_text, get_image) |
| `write_clipboard` | Flat · 平铺 | `clipboard` (set_text, set_image, clear) |
| `create_sprite` | `blank`<br>`duplicate`<br>`from_sheet` | `new_sprite`<br>`duplicate_sprite`<br>`import_sprite_sheet` |
| `open_sprite` | Flat · 平铺 | `open_sprite` |
| `save_sprite` | Flat · 平铺 | `save_sprite` |
| `close_sprite` | Flat · 平铺 | `close_sprite` |
| `inspect_sprite` | `info`<br>`cels`<br>`pixels`<br>`palette`<br>`selection`<br>`view` | `get_sprite_info`<br>`get_cels`<br>`get_pixels`<br>`get_palette`<br>`select` (get)<br>`view_settings` (read · 读取) |
| `edit_canvas` | `resize_image`<br>`resize_bounds`<br>`crop`<br>`color_mode`<br>`flip_rotate` | `resize_sprite`<br>`canvas_size`<br>`crop_sprite`<br>`change_color_mode`<br>`flip_rotate` |
| `edit_layers` | `add`<br>`update`<br>`duplicate`<br>`convert` | `add_layer`<br>`update_layer`<br>`duplicate_layer`<br>`convert_layer` |
| `edit_frames` | `add`<br>`set_duration`<br>`move` | `add_frames`<br>`set_frame_duration`<br>`move_frame` |
| `edit_cels` | `update`<br>`copy`<br>`links` | `update_cel`<br>`copy_cel`<br>`link_cels` |
| `remove_content` | `layer`<br>`merge_layers`<br>`frames`<br>`cel`<br>`clear_pixels` | `delete_layer`<br>`merge_layers`<br>`delete_frames`<br>`delete_cel`<br>`clear` |
| `draw` | `pixels`<br>`stroke`<br>`image`<br>`text`<br>`shapes` | `draw_pixels`<br>`use_tool`<br>`draw_image`<br>`draw_text`<br>`draw_shapes` |
| `edit_colors` | `replace`<br>`filter`<br>`remap`<br>`outline` | `replace_color`<br>`apply_filter`<br>`palette_remap`<br>`generate_outline` |
| `set_selection` | Flat · 平铺 | `select` (rect, ellipse, polygon, magic_wand, by_color, all, none, invert, reselect, content, modify, move, load) |
| `edit_selection` | `modify`<br>`transform` | `selection_edit`<br>`transform_selection` |
| `edit_palette` | `set`<br>`entries` | `set_palette`<br>`palette_edit` |
| `edit_tags_and_slices` | `add_tag`<br>`update_tag`<br>`delete_tag`<br>`add_slice`<br>`update_slice`<br>`delete_slice` | `add_tag`<br>`update_tag`<br>`delete_tag`<br>`add_slice`<br>`update_slice`<br>`delete_slice` |
| `inspect_metadata` | `anchors`<br>`events`<br>`properties`<br>`snapshot_diff` | `manage_anchors` (list)<br>`animation_events` (list)<br>`properties` (get)<br>`snapshot` (compare) |
| `edit_animation_tracks` | `anchors`<br>`events` | `manage_anchors` (set, delete)<br>`animation_events` (set, delete) |
| `edit_metadata` | `sprite`<br>`properties` | `set_sprite_properties`<br>`properties` (set, delete, replace) |
| `inspect_tiles` | `tileset`<br>`tilemap` | `tileset` (list, get_tile)<br>`tilemap` (get) |
| `edit_tiles` | `tileset`<br>`tilemap` | `tileset` (add, update, delete, add_tile, delete_tile, set_tile)<br>`tilemap` (set) |
| `apply_batch` | Flat · 平铺 | `batch_operations` |
| `analyze_frames` | `stats`<br>`compare`<br>`validate`<br>`palette` | `analyze_sprite`<br>`compare_frames`<br>`validate_animation`<br>`extract_palette` |
| `preview` | `png`<br>`gif` | `render_preview`<br>`preview_animation` |
| `edit_animation` | `tween`<br>`mirror` | `tween_frames`<br>`mirror_animation` |
| `export_assets` | `image`<br>`sheet`<br>`palette`<br>`selection`<br>`gif`<br>`clipboard_image` | `export`<br>`export_sprite_sheet`<br>`save_palette`<br>`select` (save)<br>`preview_animation` + `file`<br>`clipboard` (get_image) + `file` |
| `manage_snapshots` | Flat · 平铺 | `snapshot` (create, restore) |
| `export_paper2d` | Flat · 平铺 | `export_unreal` |
| `preview_scene` | Flat · 平铺 | `compose_preview` |

## Batch step IDs · 批量步骤名

Use these IDs only in `apply_batch.operations[].tool`. The server echoes the same ID in the result. 以下名称仅用于批量步骤的 `tool` 字段，结果会返回相同名称。

| 0.6 | 0.7 |
| --- | --- |
| `add_layer` | `edit_layers.add` |
| `update_layer` | `edit_layers.update` |
| `add_frames` | `edit_frames.add` |
| `set_frame_duration` | `edit_frames.set_duration` |
| `draw_pixels` | `draw.pixels` |
| `draw_shapes` | `draw.shapes` |
| `draw_text` | `draw.text` |
| `clear` | `remove_content.clear_pixels` |
| `replace_color` | `edit_colors.replace` |
| `update_cel` | `edit_cels.update` |
| `copy_cel` | `edit_cels.copy` |
| `delete_cel` | `remove_content.cel` |
| `add_tag` | `edit_tags_and_slices.add_tag` |
| `update_tag` | `edit_tags_and_slices.update_tag` |
| `delete_tag` | `edit_tags_and_slices.delete_tag` |
| `add_slice` | `edit_tags_and_slices.add_slice` |
| `update_slice` | `edit_tags_and_slices.update_slice` |
| `delete_slice` | `edit_tags_and_slices.delete_slice` |
| `manage_anchors` | `inspect_metadata.anchors` / `edit_animation_tracks.anchors` |
| `tween_frames` | `edit_animation.tween` |
| `mirror_animation` | `edit_animation.mirror` |
| `transform_selection` | `edit_selection.transform` |
| `palette_remap` | `edit_colors.remap` |
| `generate_outline` | `edit_colors.outline` |
| `animation_events` | `inspect_metadata.events` / `edit_animation_tracks.events` |
