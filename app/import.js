// Only finished invoices enter bills. File progress never counts PDF pages as files.
const importBatch={files:[],done:0,folders:new Set(),ignored:0,unread:[],paused:false,job:null}
const paths=new WeakMap()
const pathOf=file=>paths.get(file)||file.webkitRelativePath||file.name
const supportedFile=name=>/\.(pdf|jpe?g|jfif|png|webp|bmp)$/i.test(name)
let scanning=0
const filesLeft=()=>importBatch.files.length-importBatch.done
const busyImport=()=>working||scanning>0||filesLeft()>0
function importProgress(){
  const {files,done,folders,ignored,unread,paused,job}=importBatch
  const left=filesLeft()
  $('importPanel').hidden=!files.length&&!scanning&&!ignored&&!unread.length
  $('importText').textContent=scanning?'正在查找子文件夹…':(paused?(job?'本份后暂停':'已暂停'):left?'正在识别':'已处理')+' '+done+' / '+files.length+' 份'
  $('importMeter').max=files.length||1
  $('importMeter').value=done
  const path=job?pathOf(job.file):left?pathOf(files[done]):''
  const status=job?.page?'第 '+job.page.join(' / ')+' 页 · ':''
  const meta=[folders.size?folders.size+' 个目录':'',ignored?'跳过 '+ignored+' 个非票据格式':'',unread.length?unread.length+' 个无法访问':''].filter(Boolean).join(' · ')
  $('importFile').textContent=path?status+path.split('/').pop():meta
  $('importFile').title=[path,meta,...unread].filter(Boolean).join('\n')
  $('importFile').hidden=!path&&!meta
  $('importActions').hidden=!left
  $('pauseImport').textContent=paused?'继续':'暂停'
  $('skipImport').disabled=!job||job.skip
  $('stopImport').disabled=!left||!!job?.stop
  if(busyImport()){
    $('export').disabled=true
    $('export').textContent=scanning?'查找文件中':paused?'导入已暂停':left?'识别中 · '+left:'正在核对…'
  }
}
async function add(files,unread=[]){
  if(document.body.dataset.screen!=='materials')go('materials')
  message()
  const batch=importBatch
  if(!working&&!filesLeft()){
    batch.files=[];batch.done=0;batch.paused=false
    batch.ignored=0;batch.folders.clear();batch.unread=[]
  }
  batch.unread.push(...unread)
  let added=0
  for(const file of files){
    if(!supportedFile(file.name)){batch.ignored++;continue}
    const path=pathOf(file)
    if(path.includes('/'))batch.folders.add(path.slice(0,path.lastIndexOf('/')))
    batch.files.push(file)
    added++
  }
  importProgress()
  if(!added||unread.length){
    message([!added?'没有找到支持的 PDF 或图片。压缩包请先解压。':'',
      unread.length?'无法访问 '+unread.length+' 个文件或目录，请检查权限，例如 '+unread[0]:''].join(''))
  }
  if(!added){queue();return}
  await readQueue()
}

// Chromium returns directory entries in batches of at most 100; only [] means EOF.
async function collectDropped(entries){
  const files=[],unread=[],directories=[]
  async function visit(entry){
    try{
      if(entry.isDirectory){directories.push(entry);return}
      const file=await new Promise((resolve,reject)=>entry.file(resolve,reject))
      paths.set(file,entry.fullPath.replace(/^\/+/,''))
      files.push(file)
    }catch{unread.push(entry.fullPath||entry.name)}
  }
  for(const entry of entries)await visit(entry)
  for(let i=0;i<directories.length;i++){
    const directory=directories[i]
    try{
      const reader=directory.createReader()
      while(true){
        const chunk=await new Promise((resolve,reject)=>reader.readEntries(resolve,reject))
        if(!chunk.length)break
        for(const entry of chunk)await visit(entry)
      }
    }catch{unread.push(directory.fullPath||directory.name)}
  }
  return {files,unread}
}
for(const id of ['files','folder'])$(id).onchange=e=>{
  const files=Array.from(e.target.files)
  e.target.value=''
  if(files.length)add(files)
}
document.ondragover=e=>e.preventDefault()
document.ondrop=async e=>{
  e.preventDefault()
  // Capture entries synchronously, before the browser revokes access to the drop.
  const items=Array.from(e.dataTransfer.items||[]).filter(t=>t.kind==='file')
  const entries=items.map(t=>t.webkitGetAsEntry?.()||null)
  if(!entries.some(Boolean)){
    const files=Array.from(e.dataTransfer.files)
    if(!files.some(file=>supportedFile(file.name)))return message('浏览器未提供文件夹内容，请点击“选文件夹”读取子目录。')
    return add(files)
  }
  const fallback=items.flatMap((t,i)=>entries[i]?[]:[t.getAsFile()])
  scanning++;importProgress()
  let result
  try{
    result=await collectDropped(entries.filter(Boolean))
    for(const f of fallback)if(f)result.files.push(f);else result.unread.push('拖入项')
  }finally{
    scanning--
    if(!result){message('读取拖入目录失败，请使用“选文件夹”。');importProgress();queue()}
  }
  if(result)await add(result.files,result.unread)
}

async function pollJob(job){
  if(importBatch.job!==job||job.polling)return
  job.polling=true
  try{
    const state=await api('/import-state',{key:job.key,cancel:job.skip})
    if(importBatch.job===job&&state.active){
      job.page=state.page
      importProgress()
    }
  }catch{/* The read request handles errors; progress queries are optional. */}
  finally{job.polling=false}
}
$('pauseImport').onclick=()=>{
  importBatch.paused=!importBatch.paused
  importProgress()
  if(!importBatch.paused)readQueue()
}
$('skipImport').onclick=()=>{
  const job=importBatch.job
  if(!job)return
  job.skip=true
  importProgress()
  pollJob(job)
}
$('stopImport').onclick=()=>{
  if(!window.confirm('停止导入剩余文件？已识别的发票及本机台账会保留。'))return
  const batch=importBatch
  batch.files.length=batch.done+(batch.job?1:0)
  batch.paused=false
  if(batch.job){
    batch.job.stop=batch.job.skip=true
    pollJob(batch.job)
  }
  importProgress()
  queue()
}
async function readQueue(){
  if(working||importBatch.paused||!filesLeft())return
  working=true
  const batch=importBatch
  let lastDraw=0
  try{
    await updateDB()
    while(filesLeft()&&!batch.paused){
      const file=batch.files[batch.done]
      const job=batch.job={file,key:crypto.getRandomValues(new Uint32Array(4)).join('-'),skip:false}
      importProgress()
      const timer=setInterval(()=>pollJob(job),800)
      const loaded=[]
      try{
        await nameSaves
        const data=await (await post('/read?'+job.key,file)).json()
        if(data.cancelled){
          if(!job.stop)attachments.push({file,attachment:'手动跳过，可单独重新导入'})
        }else{
          for(const item of data.pagesRead){
            if(item.attachment)attachments.push({...item,file})
            else loaded.push({...item,file,ready:true})
          }
          if(!data.pagesRead.length)attachments.push({file,attachment:'空白文件'})
        }
      }catch(e){
        loaded.push({...blankEntry(),file,warnings:[e.message+'，请手动补录']})
      }finally{
        clearInterval(timer)
        batch.job=null
      }
      bills.push(...loaded)
      if(job.stop&&!loaded.length)batch.files.splice(batch.done,1)
      else batch.done++
      importProgress()
      showAttachments()
      const first=loaded[0]
      if(first&&(!active||feeOnly(active)&&active.confirmed&&first.rows.length)){
        show(first)
        lastDraw=performance.now()
      }else if(performance.now()-lastDraw>600){
        queue()
        lastDraw=performance.now()
        await new Promise(resolve=>setTimeout(resolve,0))
      }
    }
    await updateDB()
  }catch(e){
    batch.paused=!!filesLeft()
    message('导入已中断，已处理的发票仍保留。'+e.message)
  }finally{
    working=false
    if(!filesLeft())batch.paused=false
    importProgress()
    queue()
  }
  if(filesLeft()&&!batch.paused)return readQueue()
}
