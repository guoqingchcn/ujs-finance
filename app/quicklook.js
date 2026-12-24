// QuickLook-style Spacebar preview overlay for PDFs and images across workspace lists.
const quickLook=(()=>{
  const dlg=$('quickLookDialog'), stage=$('qlStage'), img=$('qlImg'), msg=$('qlMsg')
  const titleEl=$('qlTitle'), metaEl=$('qlMeta'), counterEl=$('qlCounter')
  const pageWrap=$('qlPageWrap'), pageInfo=$('qlPageInfo')
  const prevPageBtn=$('qlPrevPage'), nextPageBtn=$('qlNextPage')
  const prevItemBtn=$('qlPrevItem'), nextItemBtn=$('qlNextItem')
  const zoomOutBtn=$('qlZoomOut'), zoomResetBtn=$('qlZoomReset'), zoomInBtn=$('qlZoomIn')
  const jumpBtn=$('qlJump'), closeBtn=$('qlClose')

  const MIN_SCALE=0.5, MAX_SCALE=4, CACHE_LIMIT=12
  let items=[], index=0, pageIndex=0, scale=1, tx=0, ty=0
  let requestSeq=0, activeController=null, openerFocus=null, mode=''
  let dragging=false, moved=false, dragStartX=0, dragStartY=0, dragBaseX=0, dragBaseY=0
  const fileIds=new WeakMap()
  let nextFileId=1
  const urlCache=new Map()

  const clampScale=v=>Math.min(MAX_SCALE,Math.max(MIN_SCALE,Math.round(v*100)/100))
  const fileKey=(file,p)=>{
    if(!fileIds.has(file))fileIds.set(file,nextFileId++)
    return fileIds.get(file)+':'+p
  }
  function cacheSet(key,url){
    if(urlCache.has(key)){
      const old=urlCache.get(key)
      if(old!==url)URL.revokeObjectURL(old)
      urlCache.delete(key)
    }
    urlCache.set(key,url)
    while(urlCache.size>CACHE_LIMIT){
      const firstKey=urlCache.keys().next().value
      URL.revokeObjectURL(urlCache.get(firstKey))
      urlCache.delete(firstKey)
    }
  }
  function clearCache(){
    for(const url of urlCache.values())URL.revokeObjectURL(url)
    urlCache.clear()
  }
  function abortRequest(){
    if(activeController){activeController.abort();activeController=null}
  }

  function applyTransform(){
    img.style.transform=`translate(${tx}px, ${ty}px) scale(${scale})`
    stage.classList.toggle('qlZoomed',scale>1.01)
    zoomResetBtn.textContent=Math.round(scale*100)+'%'
    zoomOutBtn.disabled=scale<=MIN_SCALE
    zoomInBtn.disabled=scale>=MAX_SCALE
  }
  function resetView(){
    scale=1;tx=0;ty=0
    applyTransform()
  }
  function zoomAt(nextScale,clientX,clientY){
    const target=clampScale(nextScale)
    if(target===scale)return
    if(target<=1){
      scale=target;tx=0;ty=0
      return applyTransform()
    }
    if(clientX!==undefined&&clientY!==undefined){
      const rect=stage.getBoundingClientRect()
      const cx=clientX-(rect.left+rect.width/2)
      const cy=clientY-(rect.top+rect.height/2)
      const ratio=target/scale
      tx=cx-(cx-tx)*ratio
      ty=cy-(cy-ty)*ratio
    }
    scale=target
    applyTransform()
  }

  function billItem(b){
    const hasSource=Number.isInteger(b.sourcePage)&&b.sourcePage>0
    const totalPages=hasSource?(b.sourcePages||b.pages||1):(b.pages||1)
    const initPage=hasSource?b.sourcePage-1:(b===active?page:0)
    const parts=[]
    if(b.invoiceNo)parts.push('票号 '+b.invoiceNo)
    if(b.issueDate)parts.push(b.issueDate)
    if(b.total)parts.push('¥ '+yuan(signedFen(b.total)))
    const status=b.red?.length?b.red.length+' 项标红':b.confirmed?'已核对':'待复核'
    const statusClass=b.red?.length?'red':b.confirmed?'good':'warn'
    return {
      kind:'bill',ref:b,file:b.noFile?null:b.file,noFile:!!b.noFile,
      title:b.file?fileLabel(b):'未命名发票',
      subtitle:parts.join(' · '),
      status,statusClass,
      pages:b.noFile?0:totalPages,
      initialPage:Math.max(0,Math.min(Math.max(0,totalPages-1),initPage))
    }
  }
  function attachmentItem(item){
    const hasSource=Number.isInteger(item.sourcePage)&&item.sourcePage>0
    const totalPages=hasSource?(item.sourcePages||1):(item._qlPages||null)
    return {
      kind:'attachment',ref:item,file:item.file||null,noFile:!item.file,
      title:item.file?fileLabel(item):'附件',
      subtitle:item.attachment||'附件与未识别页',
      status:'附件',statusClass:'warn',
      pages:totalPages,
      initialPage:hasSource?item.sourcePage-1:0
    }
  }
  function claimItem(file){
    return {
      kind:'claim',ref:file,file,noFile:!file,
      title:file?.name||'报销申请单',
      subtitle:claimDraft?.claim?'流程单号 '+claimDraft.claim:'报销申请单原件',
      status:'申请单',statusClass:'',
      pages:file?._qlPages||null,
      initialPage:0
    }
  }
  function historyItem(r){
    const parts=[]
    if(r.invoiceNo)parts.push('票号 '+r.invoiceNo)
    if(r.issueDate)parts.push(r.issueDate)
    if(Number.isFinite(r.fen))parts.push('¥ '+yuan(r.fen))
    if(r.archivePath)parts.push('发票/'+r.archivePath)
    const state=r.work?.state||'待整理'
    const statusClass=state==='已退回'||state==='已红冲'?'red':state==='已报销'?'good':'warn'
    return {
      kind:'history',ref:r,file:null,
      archiveDigest:r.hasArchive?r.archiveDigest:'',
      noFile:!r.hasArchive,
      title:r.archiveName||r.invoiceNo||'台账发票',
      subtitle:parts.join(' · '),
      status:r.archiveCategory?state+' · '+r.archiveCategory:state,
      statusClass,
      pages:r.hasArchive?Math.max(1,r.archivePages||1):0,
      initialPage:r.hasArchive?Math.max(0,r.archivePage||0):0
    }
  }

  function updateHeader(item){
    titleEl.textContent=item.title
    titleEl.title=item.title
    metaEl.replaceChildren()
    if(item.subtitle){
      const span=document.createElement('span')
      span.textContent=item.subtitle
      metaEl.append(span)
    }
    if(item.status){
      const badge=document.createElement('b')
      badge.className=item.statusClass
      badge.textContent=item.status
      metaEl.append(badge)
    }
    counterEl.textContent=items.length>1?(index+1)+' / '+items.length:''
    prevItemBtn.hidden=nextItemBtn.hidden=items.length<=1
    prevItemBtn.disabled=index<=0
    nextItemBtn.disabled=index>=items.length-1
    const total=item.pages||1
    pageWrap.hidden=item.noFile||total<=1
    pageInfo.textContent='第 '+(pageIndex+1)+' / '+total+' 页'
    prevPageBtn.disabled=pageIndex<=0
    nextPageBtn.disabled=pageIndex>=total-1
    jumpBtn.hidden=!(mode==='audit'&&item.kind==='bill')
  }

  async function fetchPreview(item,p,signal){
    const key=item.archiveDigest?('arch:'+item.archiveDigest+':'+p):fileKey(item.file,p)
    if(urlCache.has(key))return urlCache.get(key)
    const response=item.archiveDigest
      ?await post('/archive/preview',JSON.stringify({digest:item.archiveDigest,page:p}),signal)
      :await post('/preview?'+p,item.file,signal)
    const blob=await response.blob()
    const url=URL.createObjectURL(blob)
    cacheSet(key,url)
    return url
  }
  function prefetch(item,p){
    if((!item.file&&!item.archiveDigest)||!item.pages||p<0||p>=item.pages)return
    const key=item.archiveDigest?('arch:'+item.archiveDigest+':'+p):fileKey(item.file,p)
    if(urlCache.has(key))return
    fetchPreview(item,p).catch(()=>{})
  }

  async function renderCurrent(){
    const item=items[index]
    if(!item)return
    abortRequest()
    const seq=++requestSeq
    resetView()
    updateHeader(item)
    if(item.noFile||(!item.file&&!item.archiveDigest)){
      img.hidden=true
      img.removeAttribute('src')
      msg.hidden=false
      msg.textContent=item.kind==='history'
        ?'该台账记录尚未关联本机归档原件，重新导入原票后即可按空格预览。可按 ↑ / ↓ 切换其他记录。'
        :'该条目为手动录入且未附加原票文件。可按 ↑ / ↓ 切换其他发票。'
      return
    }
    img.hidden=true
    msg.hidden=false
    msg.textContent='正在载入预览…'
    const controller=activeController=new AbortController()
    try{
      if(item.pages===null&&item.file){
        const res=await post('/reference',item.file,controller.signal)
        const info=await res.json()
        if(seq!==requestSeq)return
        item.pages=Math.max(1,info.pages||1)
        if(item.kind==='attachment')item.ref._qlPages=item.pages
        else if(item.kind==='claim')item.file._qlPages=item.pages
        pageIndex=Math.min(pageIndex,item.pages-1)
        updateHeader(item)
      }
      const url=await fetchPreview(item,pageIndex,controller.signal)
      if(seq!==requestSeq)return
      img.src=url
      img.alt=item.title+' · 第 '+(pageIndex+1)+' 页'
      await img.decode().catch(()=>{})
      if(seq!==requestSeq)return
      msg.hidden=true
      img.hidden=false
      prefetch(item,pageIndex+1)
      if(pageIndex>0)prefetch(item,pageIndex-1)
    }catch(err){
      if(seq!==requestSeq||err?.name==='AbortError')return
      img.hidden=true
      msg.hidden=false
      msg.textContent='无法预览此文件：'+(err.message||'请检查文件是否损坏或格式不受支持')
    }finally{
      if(activeController===controller)activeController=null
    }
  }

  function stepItem(delta){
    const target=index+delta
    if(target<0||target>=items.length)return
    index=target
    pageIndex=items[index].initialPage||0
    if(mode==='materials'&&items[index].kind==='bill'&&items[index].ref!==active){
      show(items[index].ref)
    }else if(mode==='history'){
      window._historySelected=index
      const body=$('historyRows')
      if(body){
        const targetRow=body.children[index]
        for(const rowEl of body.children)rowEl.classList.toggle('qlRowSelected',rowEl===targetRow)
        targetRow?.scrollIntoView?.({block:'nearest'})
      }
    }
    renderCurrent()
  }
  function stepPage(delta){
    const item=items[index]
    if(!item||item.noFile||!item.pages||item.pages<=1)return
    const target=pageIndex+delta
    if(target<0||target>=item.pages)return
    pageIndex=target
    renderCurrent()
  }

  function openList(list,startIndex,ctxMode){
    if(!list.length)return false
    openerFocus=document.activeElement
    items=list
    index=Math.max(0,Math.min(list.length-1,startIndex||0))
    mode=ctxMode||''
    pageIndex=items[index].initialPage||0
    if(!dlg.open)dlg.showModal()
    renderCurrent()
    closeBtn.focus({preventScroll:true})
    return true
  }
  function close(){
    if(!dlg.open)return
    requestSeq++
    abortRequest()
    dlg.close()
    img.removeAttribute('src')
    clearCache()
    if(openerFocus&&typeof openerFocus.focus==='function'&&document.contains(openerFocus)){
      openerFocus.focus({preventScroll:true})
    }
    openerFocus=null
  }

  function isEditableTarget(el){
    if(!el||el===document.body||el===document.documentElement)return false
    if(el.isContentEditable)return true
    const tag=el.tagName
    if(tag==='TEXTAREA'||tag==='SELECT')return true
    if(tag==='INPUT'){
      const type=(el.type||'text').toLowerCase()
      return !['button','submit','reset'].includes(type)
    }
    return false
  }
  function isSpacePreviewableControl(el){
    if(!el)return false
    if(el.closest('[data-ql-ignore]'))return false
    return !!(el.closest('#list button')||el.closest('#auditRows button')||
      el.closest('#extraList .bar')||el.closest('#extraList')||
      el.closest('#auditRows')||el.closest('#preview')||
      el.closest('#historyRows tr'))
  }
  function isGenericInteractive(el){
    if(!el||el===document.body||el===document.documentElement)return false
    return !!el.closest('button,a,summary,[role="button"],input,textarea,select,label')
  }

  function resolveContext(target){
    const openDialogs=[...document.querySelectorAll('dialog[open]')].filter(d=>d!==dlg)
    const topDialog=openDialogs.at(-1)||null
    if(topDialog){
      if(topDialog.id==='extraDialog'){
        if(!attachments.length)return null
        const row=target?.closest?.('#extraList .bar')
        const start=row?Number(row.dataset.extraIndex||0):0
        return {mode:'extra',items:attachments.map(attachmentItem),index:start}
      }
      if(topDialog.id==='auditDialog'){
        const list=window._auditBills||[]
        if(!list.length)return null
        const btn=target?.closest?.('#auditRows button')
        let start=btn?Number(btn.dataset.auditIndex||0):list.indexOf(active)
        if(start<0)start=0
        return {mode:'audit',items:list.map(billItem),index:start}
      }
      if(topDialog.id==='historyDialog'){
        const list=window._historyRows||[]
        if(!list.length)return null
        const row=target?.closest?.('#historyRows tr')
        let start=row?Number(row.dataset.historyIndex||0):(window._historySelected||0)
        if(start<0||start>=list.length)start=0
        return {mode:'history',items:list.map(historyItem),index:start}
      }
      return null
    }
    const screen=document.body.dataset.screen
    if(screen==='materials'){
      const list=bills.filter(b=>b.ready&&visible(b))
      if(!list.length)return null
      const btn=target?.closest?.('#list button')
      let start=btn&&btn._qlBill?list.indexOf(btn._qlBill):list.indexOf(active)
      if(start<0)start=0
      return {mode:'materials',items:list.map(billItem),index:start}
    }
    if(screen==='claims'&&window._claimPdfFile){
      return {mode:'claims',items:[claimItem(window._claimPdfFile)],index:0}
    }
    return null
  }

  function handleKeyDown(e){
    if(e.isComposing)return
    if(dlg.open){
      if(e.code==='Space'||e.key===' '||e.key==='Escape'){
        e.preventDefault();e.stopPropagation();close();return
      }
      if(e.key==='ArrowLeft'||e.key==='PageUp'){e.preventDefault();e.stopPropagation();stepPage(-1);return}
      if(e.key==='ArrowRight'||e.key==='PageDown'){e.preventDefault();e.stopPropagation();stepPage(1);return}
      if(e.key==='ArrowUp'||e.key==='k'||e.key==='K'){e.preventDefault();e.stopPropagation();stepItem(-1);return}
      if(e.key==='ArrowDown'||e.key==='j'||e.key==='J'){e.preventDefault();e.stopPropagation();stepItem(1);return}
      if(e.key==='+'||e.key==='='){e.preventDefault();e.stopPropagation();zoomAt(scale+0.25);return}
      if(e.key==='-'||e.key==='_'){e.preventDefault();e.stopPropagation();zoomAt(scale-0.25);return}
      if(e.key==='0'){e.preventDefault();e.stopPropagation();resetView();return}
      if(e.key==='1'){e.preventDefault();e.stopPropagation();zoomAt(scale>1.05?1:1.8);return}
      return
    }
    if((e.code!=='Space'&&e.key!==' ')||e.repeat||e.ctrlKey||e.altKey||e.metaKey||e.shiftKey)return
    const target=e.target
    if(isEditableTarget(target))return
    if(isGenericInteractive(target)&&!isSpacePreviewableControl(target))return
    const ctx=resolveContext(target)
    if(!ctx)return
    e.preventDefault()
    e.stopPropagation()
    openList(ctx.items,ctx.index,ctx.mode)
  }

  window.addEventListener('keydown',handleKeyDown,true)

  prevPageBtn.onclick=()=>stepPage(-1)
  nextPageBtn.onclick=()=>stepPage(1)
  prevItemBtn.onclick=()=>stepItem(-1)
  nextItemBtn.onclick=()=>stepItem(1)
  zoomOutBtn.onclick=()=>zoomAt(scale-0.25)
  zoomInBtn.onclick=()=>zoomAt(scale+0.25)
  zoomResetBtn.onclick=()=>resetView()
  closeBtn.onclick=()=>close()
  jumpBtn.onclick=()=>{
    const item=items[index]
    if(!item||item.kind!=='bill')return
    close()
    if($('auditDialog').open)$('auditDialog').close()
    $('filter').checked=$('redFilter').checked=false
    show(item.ref)
  }
  dlg.addEventListener('cancel',e=>{e.preventDefault();close()})

  stage.addEventListener('wheel',e=>{
    if(img.hidden)return
    e.preventDefault()
    const delta=e.deltaY<0?0.2:-0.2
    zoomAt(scale+delta,e.clientX,e.clientY)
  },{passive:false})

  img.addEventListener('dblclick',e=>{
    e.stopPropagation()
    if(scale>1.05)resetView()
    else zoomAt(2,e.clientX,e.clientY)
  })

  stage.addEventListener('pointerdown',e=>{
    if(e.button!==0)return
    moved=false
    if(scale>1.01&&e.target===img){
      dragging=true
      dragStartX=e.clientX;dragStartY=e.clientY
      dragBaseX=tx;dragBaseY=ty
      stage.classList.add('qlDragging')
      stage.setPointerCapture(e.pointerId)
    }
  })
  stage.addEventListener('pointermove',e=>{
    if(!dragging)return
    const dx=e.clientX-dragStartX, dy=e.clientY-dragStartY
    if(Math.abs(dx)>3||Math.abs(dy)>3)moved=true
    tx=dragBaseX+dx;ty=dragBaseY+dy
    applyTransform()
  })
  const endDrag=e=>{
    if(!dragging)return
    dragging=false
    stage.classList.remove('qlDragging')
    try{stage.releasePointerCapture(e.pointerId)}catch{}
  }
  stage.addEventListener('pointerup',endDrag)
  stage.addEventListener('pointercancel',endDrag)
  stage.addEventListener('click',e=>{
    if(moved){moved=false;return}
    if(e.target===stage)close()
  })

  return {
    openBill(b){
      const list=bills.filter(x=>x.ready&&visible(x))
      const start=Math.max(0,list.indexOf(b||active))
      return openList(list.map(billItem),start,'materials')
    },
    openAttachment(startIndex=0){
      return openList(attachments.map(attachmentItem),startIndex,'extra')
    },
    openAudit(startIndex=0){
      const list=window._auditBills||[]
      return openList(list.map(billItem),startIndex,'audit')
    },
    openClaim(file){
      const target=file||window._claimPdfFile
      return target?openList([claimItem(target)],0,'claims'):false
    },
    openHistory(startIndex=0){
      const list=window._historyRows||[]
      return openList(list.map(historyItem),startIndex,'history')
    },
    close,
    _helpers:{clampScale,isEditableTarget}
  }
})()
if($('quickLookBtn'))$('quickLookBtn').onclick=()=>quickLook.openBill(active)
if($('quickLookClaim'))$('quickLookClaim').onclick=()=>quickLook.openClaim()
