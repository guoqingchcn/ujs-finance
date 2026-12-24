// Offline guide reader supporting bundled UJS guide and custom university guides with optional toc.json.
function activeGuideOffset(){
  if(schoolInfo.guide){
    return Number(schoolInfo.guideToc?.pageOffset||0)
  }
  return schoolInfo.hasDefaultGuide?1:0
}
function guideReference(node,value){
  const match=/〔指南第(\d+(?:[、–-]\d+)*)页〕$/.exec(value)
  if(!match){node.textContent=value;return}
  node.append(value.slice(0,match.index),'〔指南第')
  match[1].split('、').forEach((part,i)=>{
    if(i)node.append('、')
    const link=document.createElement('button')
    link.className='guideRef'
    link.textContent=part
    link.title='查看指南第'+part+'页'
    link.setAttribute('aria-label',link.title)
    link.onclick=()=>openGuide(Math.max(0,parseInt(part,10)-1-activeGuideOffset()))
    node.append(link)
  })
  node.append('页〕')
}

const openGuide=(()=>{
  const reader=$('guideReader'), canvas=$('guideCanvas')
  const ujsChaptersList=[
    [0,'封面'],[1,'原文目录'],[2,'日常报销注意事项'],[4,'差旅费'],[7,'国内差旅住宿标准'],
    [14,'因公出国（境）'],[15,'材料费'],[17,'测试化验加工费'],[18,'委托业务费'],
    [19,'版面、印刷及图书购置费'],[21,'设备费'],[23,'家具'],[24,'公务接待'],
    [25,'业务接待'],[27,'外宾接待'],[29,'加班工作餐'],[30,'会议费'],[33,'培训费']
  ]
  const hasGuideAvailable=()=>!!(schoolInfo.guide||schoolInfo.hasDefaultGuide)
  const chapters=()=>{
    if(schoolInfo.guide){
      return Array.isArray(schoolInfo.guideToc?.chapters)?schoolInfo.guideToc.chapters:[]
    }
    return schoolInfo.hasDefaultGuide?ujsChaptersList:[]
  }
  const printedNo=i=>{
    const off=activeGuideOffset()
    const num=i+1+off
    return num>0?num:null
  }
  const pageLabel=i=>{
    if(!schoolInfo.guide&&schoolInfo.hasDefaultGuide&&i===0)return '封面'
    const p=printedNo(i)
    return p!==null?'第 '+p+' 页':'PDF 第 '+(i+1)+' 页'
  }
  const pageBadge=i=>{
    if(!schoolInfo.guide&&schoolInfo.hasDefaultGuide&&i===0)return '—'
    const p=printedNo(i)
    return p!==null?String(p):'P'+(i+1)
  }
  const compact=text=>text.normalize('NFKC').replace(/\s/g,'').toLowerCase()
  let pages, current=0, request=0
  function showIndex(show){
    reader.classList.toggle('showIndex',show)
    $('toggleIndex').setAttribute('aria-expanded',show)
  }
  function markCurrent(){
    const list=chapters()
    const activePage=$('guideSearch').value.trim()?current:(list.filter(([p])=>p<=current).at(-1)?.[0]??current)
    for(const button of $('guideResults').children){
      const selected=Number(button.dataset.index)===activePage
      button.setAttribute('aria-current',selected?'page':'false')
      if(!$('guideSearch').value.trim()){
        const index=Number(button.dataset.index)
        const span=button.querySelector('span')
        if(span)span.textContent=selected&&index!==current?'当前 '+pageBadge(current):pageBadge(index)
      }
      if(selected&&button.offsetHeight)button.scrollIntoView({block:'nearest'})
    }
  }
  function drawIndex(){
    const query=compact($('guideSearch').value)
    const frag=document.createDocumentFragment()
    function add(i,name,snippet=''){
      const button=document.createElement('button'), label=document.createElement('span')
      button.dataset.index=i
      label.textContent=pageBadge(i)
      button.append(name,label)
      if(snippet){
        const small=document.createElement('small')
        small.textContent=snippet
        button.append(small)
      }
      button.onclick=()=>{showIndex(false);loadPage(i)}
      frag.append(button)
    }
    if(query){
      pages.forEach((page,i)=>{
        const pos=compact(page).indexOf(query)
        if(pos<0)return
        add(i,pageLabel(i),(pos>9?'…':'')+page.slice(Math.max(0,pos-9),pos+query.length+21))
      })
    }else{
      const list=chapters()
      if(list.length)for(const [i,title] of list){if(i<pages.length)add(i,title)}
      else pages.forEach((_,i)=>add(i,pageLabel(i)))
    }
    $('resetSearch').hidden=!query
    const hasChapters=chapters().length>0
    $('indexLabel').textContent=query?'匹配 '+frag.childNodes.length+' 页':hasChapters?'章节目录':'页面目录'
    $('guideResults').replaceChildren(frag.childNodes.length?frag:'没有找到，请换个关键词。')
    $('guideResults').scrollTop=0
    markCurrent()
  }
  const sheets=$('guideSheets')
  const images=new Map()
  let frame=0
  function zoom(mode){
    canvas.classList.toggle('large',mode==='large')
    canvas.classList.toggle('fit',mode==='fit')
    $('guideFit').textContent=mode==='fit'?'适宽':'整页'
    $('guideZoom').textContent=mode==='large'?'适宽':'放大'
    position()
  }
  function release(i){
    const item=images.get(i)
    if(!item)return
    item.controller.abort()
    if(item.url)URL.revokeObjectURL(item.url)
    item.img.remove()
    images.delete(i)
  }
  async function render(i){
    if(images.has(i)||!sheets.children[i])return
    const holder=sheets.children[i], img=new Image()
    const item={img,controller:new AbortController()}
    images.set(i,item)
    holder.textContent='正在读取 '+pageLabel(i)+'…'
    try{
      const response=await post('/guide/page',JSON.stringify({index:i}),item.controller.signal)
      const blob=await response.blob()
      if(images.get(i)!==item)return
      img.src=item.url=URL.createObjectURL(blob)
      img.alt='日常业务报销指南 · '+pageLabel(i)
      await img.decode()
      if(images.get(i)!==item)return
      if(i===current)img.id='guideImage'
      img.onclick=$('guideZoom').onclick
      holder.replaceChildren(img)
    }catch(e){
      if(images.get(i)!==item)return
      const retry=document.createElement('button')
      retry.textContent=pageLabel(i)+' 加载失败，点击重试'
      retry.onclick=()=>{release(i);render(i)}
      holder.replaceChildren(retry)
    }
  }
  function selectPage(index){
    current=index
    $('guidePage').value=String(current)
    $('guidePosition').textContent='PDF '+(current+1)+' / '+pages.length
    $('guidePdf').href='/guide.pdf#page='+(current+1)
    $('guidePrev').disabled=current===0
    $('guideNext').disabled=current===pages.length-1
    markCurrent()
    for(const [i,item] of images){
      if(Math.abs(i-current)>2)release(i)
      else item.img.id=i===current?'guideImage':''
    }
    for(const i of [current,current+1,current-1,current+2,current-2])render(i)
  }
  function position(){
    if(!pages||!reader.open||!sheets.children.length)return
    const padding=parseFloat(getComputedStyle(canvas).paddingLeft)
    const width=canvas.clientWidth-2*padding
    if(width<=0)return
    const fit=Math.min(width,(canvas.clientHeight-2*padding)*842/595)
    sheets.style.width=(canvas.classList.contains('fit')?fit:canvas.classList.contains('large')?Math.max(1150,width*1.55):width)+'px'
    canvas.scrollTo(0,sheets.children[current].offsetTop-padding)
    selectPage(current)
  }
  canvas.onscroll=()=>{
    if(frame)return
    frame=requestAnimationFrame(()=>{
      frame=0
      if(!reader.open||!sheets.children.length||sheets.children.length<2)return
      const stride=sheets.children[1].offsetTop-sheets.children[0].offsetTop
      if(stride<=0)return
      const bottom=canvas.scrollHeight-canvas.clientHeight-canvas.scrollTop<2
      const i=bottom?pages.length-1:Math.max(0,Math.min(pages.length-1,Math.floor((canvas.scrollTop+Math.min(canvas.clientHeight*.4,stride*.5))/stride)))
      if(current!==i)selectPage(i)
    })
  }
  new ResizeObserver(position).observe(canvas)
  async function loadPage(index){
    const id=++request
    if(!hasGuideAvailable()){
      $('guidePdf').hidden=true
      $('guidePrev').disabled=$('guideNext').disabled=$('guideZoom').disabled=true
      $('guidePosition').textContent=''
      $('guideResults').textContent='尚未上传本校指南。'
      $('guideLoading').textContent='当前版本未内置高校指南。请点顶部“学校配置”上传本校报销指南 PDF，或导入学校配置包。'
      return
    }
    $('guidePdf').hidden=false
    try{
      if(!pages){
        $('guideLoading').textContent='正在读取本地指南…'
        const text=await api('/guide/text',{})
        if(id!==request)return
        pages=text.map(compact)
        $('guidePage').replaceChildren(...pages.map((_,i)=>new Option(pageLabel(i),i)))
        sheets.replaceChildren(...pages.map((_,i)=>{
          const section=document.createElement('div')
          section.className='guideSheet'
          section.setAttribute('aria-label',pageLabel(i))
          return section
        }))
        $('guideLoading').textContent=''
        drawIndex()
      }
      current=Math.min(pages.length-1,Math.max(0,index))
      $('guideZoom').disabled=false
      position()
    }catch(error){$('guideLoading').textContent=error.message||'指南加载失败，请先在学校配置中上传本校报销指南 PDF。'}
  }
  $('guideSearch').oninput=()=>{if(pages)drawIndex()}
  $('resetSearch').onclick=()=>{$('guideSearch').value='';drawIndex()}
  $('toggleIndex').onclick=()=>showIndex(!reader.classList.contains('showIndex'))
  $('guidePage').onchange=e=>loadPage(Number(e.target.value))
  $('guidePrev').onclick=()=>loadPage(current-1)
  $('guideNext').onclick=()=>loadPage(current+1)
  $('guideFit').onclick=()=>zoom(canvas.classList.contains('fit')?'width':'fit')
  $('guideZoom').onclick=()=>zoom(canvas.classList.contains('large')?'width':'large')

  $('closeGuide').onclick=()=>reader.close()
  reader.onclose=()=>{request++;for(const i of images.keys())release(i)}
  reader.onkeydown=e=>{
    if(e.target.matches('input,select')||e.altKey||e.ctrlKey||!pages)return
    if(e.key==='ArrowLeft'||e.key==='ArrowRight'){
      e.preventDefault()
      $(e.key==='ArrowLeft'?'guidePrev':'guideNext').click()
    }
  }
  function open(index=current){
    showIndex(false)
    zoom('width')
    $('guideSearch').value=''
    reader.showModal()
    if(pages)drawIndex()
    loadPage(index)
  }
  function reset(){
    request++
    pages=null
    current=0
    for(const i of [...images.keys()])release(i)
    sheets.replaceChildren()
    $('guidePage').replaceChildren()
    $('guideLoading').textContent=''
  }
  return Object.assign(open,{reset})
})()
for(const button of document.querySelectorAll('[data-guide]'))button.onclick=()=>openGuide()
