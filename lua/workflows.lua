-- Included after the timeline handlers, in the same runtime in all three modes.
do
handler("draw_reference", true, function(a)
  local spr = MCP.sprite(a.sprite)
  local layer = editable(MCP.layer(spr,a.layer))
  local frame = MCP.frame(spr,a.frame)
  if spr.colorMode ~= ColorMode.RGB or layer.isBackground then fail("Use a transparent RGB image layer") end
  local pos = Point(a.x or 0,a.y or 0)
  if pos.x+a.width > spr.width or pos.y+a.height > spr.height then fail("Reference exceeds canvas") end
  local src = load_image(a.file,spr,false)
  local w,h = src.width,src.height
  if w*h > 4194304 or w < a.width or h < a.height then fail("Reference must fit 4 megapixels and cover the output") end
  if src.colorMode ~= ColorMode.RGB then fail("Use an RGB or indexed reference") end
  -- Clear the connected border in the private image. An enclosed island of the
  -- same color survives. Use four neighbors so touching corners do not leak.
  if a.background then
    local bg, tol = MCP.color(a.background), a.tolerance or 0
    local queue, seen = {}, {}
    local function visit(x,y)
      if x<0 or y<0 or x>=w or y>=h then return end
      local idx = y*w+x
      if seen[idx] then return end
      local p = src:getPixel(x,y)
      if pc.rgbaA(p)==0 or math.max(math.abs(pc.rgbaR(p)-bg.red),
         math.abs(pc.rgbaG(p)-bg.green),math.abs(pc.rgbaB(p)-bg.blue))<=tol then
        seen[idx] = true
        src:drawPixel(x,y,0)
        queue[#queue+1] = idx
      end
    end
    for x=0,w-1 do visit(x,0); visit(x,h-1) end
    for y=0,h-1 do visit(0,y); visit(w-1,y) end
    while #queue>0 do
      local idx = table.remove(queue)
      local x,y = idx%w,idx//w
      visit(x-1,y); visit(x+1,y); visit(x,y-1); visit(x,y+1)
    end
  elseif a.tolerance then fail("tolerance requires background") end
  local colors = {}
  for i,c in ipairs(a.palette) do
    local v = MCP.color(c)
    colors[i] = {v.red,v.green,v.blue,v.rgbaPixel}
  end
  check_size(a.width*a.height*#colors)
  local out = Image(a.width,a.height,ColorMode.RGB)
  out:clear()
  for y=0,a.height-1 do
    for x=0,a.width-1 do
      local r,g,b,alpha,n = 0,0,0,0,0
      for sy=y*h//a.height, (y+1)*h//a.height-1 do
        for sx=x*w//a.width, (x+1)*w//a.width-1 do
          local p = src:getPixel(sx,sy)
          local k = pc.rgbaA(p)
          r,g,b = r+k*pc.rgbaR(p),g+k*pc.rgbaG(p),b+k*pc.rgbaB(p)
          alpha,n = alpha+k,n+1
        end
      end
      if alpha >= (a.alphaThreshold or 128)*n then
        local best, pixel = math.huge
        for _,v in ipairs(colors) do
          local d = (v[1]-r/alpha)^2+(v[2]-g/alpha)^2+(v[3]-b/alpha)^2
          if d < best then best,pixel = d,v[4] end
        end
        out:drawPixel(x,y,pixel)
      end
    end
  end
  local cel = MCP.place_image(spr,layer,frame,out,pos,{mode="copy"})
  return MCP.cel_info(cel)
end)

handler("foot_slide",false,function(a)
  local spr = MCP.sprite(a.sprite)
  local layer = MCP.layer(spr,a.layer)
  if not layer.isImage or layer.isTilemap then fail("Choose a foot image layer") end
  if a.groundY >= spr.height then fail("groundY outside canvas") end
  local list = scope(spr,a)
  table.sort(list)
  check_size(#list*spr.width)
  local contacts, issues, pairsChecked = json.array({}),json.array({}),0
  local prev
  for _,n in ipairs(list) do
    local cel = layer:cel(n)
    local left,right
    if cel and cel.opacity>0 and layer.opacity>0 then
      local y = a.groundY-cel.position.y
      local img = cel.image
      if y>=0 and y<img.height then
        local opaque = visible(spr,layer.isBackground,n)
        for x=math.max(0,cel.position.x),math.min(spr.width-1,cel.position.x+img.width-1) do
          if opaque(img:getPixel(x-cel.position.x,y)) then
            left,right = left or x,x
          end
        end
      end
    end
    if left then
      local contact = {frame=n,x=(left+right)/2}
      contacts[#contacts+1]=contact
      if prev and prev.frame==n-1 then
        pairsChecked=pairsChecked+1
        local slip = contact.x-prev.x-(a.travelX or 0)
        if math.abs(slip)>(a.tolerance or 0) then
          issues[#issues+1]={frame=n,fromFrame=prev.frame,slipX=slip}
        end
      end
      prev=contact
    else prev=nil end
  end
  return {contacts=contacts,checkedPairs=pairsChecked,issues=issues,
          status=pairsChecked==0 and "unknown" or (#issues>0 and "sliding" or "ok")}
end)

local mirrors = {east="west",west="east",north_east="north_west",north_west="north_east",
                 south_east="south_west",south_west="south_east"}
local function directions(spr,a)
  if not a.prefix:find("%S") then fail("Missing direction prefix") end
  native_strings(a.prefix,"prefix")
  local order = a.directions == 4 and {"north","east","south","west"} or
    {"north","north_east","east","south_east","south","south_west","west","north_west"}
  local rows,byName = json.array({}),{}
  for i,key in ipairs(order) do
    local name = a.prefix.."_"..key
    local tag = find_named(spr.tags,name,"tag")
    local source = mirrors[key] and find_named(spr.tags,a.prefix.."_"..mirrors[key],"tag")
    local row = {direction=key,tag=name,status=tag and "existing" or (source and "mirror" or "draw")}
    local pose = tag or source
    if pose then
      if not tag then row.source = pose.name end
      row.first,row.last = pose.fromFrame.frameNumber,pose.toFrame.frameNumber
      row.previewFrame = MCP.reverse_playback(ani_dir_name(pose.aniDir)) and row.last or row.first
    end
    rows[i],byName[key]=row,row
  end
  return rows,byName
end

handler("preview_directions",false,function(a)
  local spr = MCP.sprite(a.sprite)
  MCP.timeline_tracks(spr)
  local rows = directions(spr,a)
  check_size(spr.width*spr.height*#rows)
  local sheet = Image(spr.width*4,spr.height*(#rows//4),ColorMode.RGB)
  sheet:clear()
  for i,row in ipairs(rows) do
    if row.previewFrame then
      local im = MCP.render(spr,row.previewFrame)
      if row.source then im:flip(FlipType.HORIZONTAL) end
      sheet:drawImage(im,Point((i-1)%4*spr.width,(i-1)//4*spr.height))
    end
  end
  sheet:saveAs(a.out)
  return {directions=rows,columns=4,review="Check asymmetric details before mirroring. Blank missing poses require hand drawing."}
end)

handler("make_directions",true,function(a)
  local spr = MCP.sprite(a.sprite)
  local _,byName = directions(spr,a)
  for _,key in ipairs(a.generate) do
    local row = byName[key]
    if not row or not row.source then fail("Direction %s already exists or needs hand drawing",key) end
  end
  local created = json.array({})
  app.transaction("MCP generate directions",function()
    for _,key in ipairs(a.generate) do
      local row = byName[key]
      created[#created+1] = MCP.handlers.mirror_animation.fn{sprite=spr.id,tag=row.source,newTag=row.tag}
    end
  end)
  return {created=created}
end)

-- Only transfer pixels which still match the pre-edit pose. Anchors and all
-- pixel comparisons are read again at commit time. No pending preview state.
local function patch(a,apply)
  local spr = MCP.sprite(a.sprite)
  local layer = editable(MCP.layer(spr,a.layer))
  if spr.colorMode~=ColorMode.RGB or layer.isBackground then fail("Use a transparent RGB image layer") end
  local frames,selected = scope(spr,a)
  if a.sourceFrame==a.baseFrame or selected[a.sourceFrame] or selected[a.baseFrame] then
    fail("Base, corrected source and targets must be distinct")
  end
  local rect = rect_in(a.rect)
  if rect.x+rect.width>spr.width or rect.y+rect.height>spr.height then fail("Patch outside canvas") end
  check_size(rect.width*rect.height*(#frames+2))
  local points,counts = {},{}
  for _,p in ipairs(read_track(spr,anchorTrack)) do
    if p.name==a.anchor then points[p.frame]=p end
  end
  for _,cel in ipairs(layer.cels) do
    local id = cel.image.id
    counts[id]=(counts[id] or 0)+1
  end
  local function region(n)
    local c=layer:cel(n)
    local p,origin=points[n],points[a.sourceFrame]
    if not p or not origin or not c then return nil,"missing cel or anchor" end
    local dx,dy=MCP.anchor_difference(p.x,origin.x),MCP.anchor_difference(p.y,origin.y)
    -- Bound the deltas before adding even a small canvas coordinate.
    if dx < -rect.x or dy < -rect.y or dx > spr.width-rect.width-rect.x or
       dy > spr.height-rect.height-rect.y then return nil,"outside canvas" end
    local x,y=rect.x+dx,rect.y+dy
    return {cel=c,x=x,y=y,image=c.image,ox=x-c.position.x,oy=y-c.position.y}
  end
  local src,base=region(a.sourceFrame),region(a.baseFrame)
  if not src or not base then fail("Source and base require aligned cels and anchors") end
  local _,transparent=visible(spr,layer.isBackground,a.sourceFrame)
  local function get(t,x,y)
    x,y=x+t.ox,y+t.oy
    if x<0 or y<0 or x>=t.image.width or y>=t.image.height then return transparent end
    return t.image:getPixel(x,y)
  end
  local changes,plans,total=json.array({}),{},0
  local sheet,cols
  if not apply then
    cols=math.ceil(math.sqrt(#frames))
    local w,h=cols*rect.width,math.ceil(#frames/cols)*rect.height
    check_size(2*w*h)
    sheet=Image(2*w,h,ColorMode.RGB)
    sheet:clear()
  end
  for i,n in ipairs(frames) do
    local t,why=region(n)
    local row={frame=n,changed=0,diverged=0}
    changes[i]=row
    if not t then row.skip=why
    elseif counts[t.image.id]>1 then row.skip="linked cel"
    else
      row.x,row.y=t.x,t.y
      local area=Rectangle(t.x,t.y,rect.width,rect.height)
      local union=t.cel.bounds:union(area)
      total=total+union.width*union.height
      check_size(total)
      local img,pos=MCP.grow_image(spr,t.cel,area)
      for y=0,rect.height-1 do
        for x=0,rect.width-1 do
          local old,new,current=get(base,x,y),get(src,x,y),get(t,x,y)
          if old~=new and current~=new then
            if current==old then
              img:drawPixel(t.x-pos.x+x,t.y-pos.y+y,new)
              row.changed=row.changed+1
            else row.diverged=row.diverged+1 end
          end
        end
      end
      if row.changed>0 then plans[#plans+1]={cel=t.cel,image=img,pos=pos} end
      if sheet then
        local x,y=2*((i-1)%cols)*rect.width,((i-1)//cols)*rect.height
        local before=Image(t.image,Rectangle(t.ox,t.oy,rect.width,rect.height))
        local after=Image(img,Rectangle(t.x-pos.x,t.y-pos.y,rect.width,rect.height))
        sheet:drawImage(before,Point(x,y))
        sheet:drawImage(after,Point(x+rect.width,y))
      end
    end
  end
  if sheet then sheet:saveAs(a.out)
  elseif #plans>0 then
    app.transaction("MCP propagate patch",function()
      for _,p in ipairs(plans) do p.cel.image,p.cel.position=p.image,p.pos end
    end)
  else MCP.ctx.touched[spr]=nil end
  return {frames=changes,affected=#plans,columns=cols}
end
handler("preview_patch",false,function(a) return patch(a,false) end)
handler("apply_patch",true,function(a) return patch(a,true) end)
end
