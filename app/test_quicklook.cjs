const {test}=require('node:test')
const assert=require('node:assert/strict')
const {readFileSync}=require('node:fs')
const {join}=require('node:path')
const vm=require('node:vm')

function makeEl(id,tag='div',extra={}){
  const listeners=new Map()
  const classes=new Set()
  const el={
    id,tagName:tag.toUpperCase(),dataset:{},style:{},hidden:false,disabled:false,open:false,
    textContent:'',title:'',src:'',alt:'',children:[],parent:null,
    classList:{
      toggle(name,force){
        const has=classes.has(name)
        const next=force===undefined?!has:!!force
        if(next)classes.add(name);else classes.delete(name)
        return next
      },
      add(name){classes.add(name)},
      remove(name){classes.delete(name)},
      contains(name){return classes.has(name)}
    },
    addEventListener(type,fn){
      if(!listeners.has(type))listeners.set(type,[])
      listeners.get(type).push(fn)
    },
    dispatch(type,event={}){
      for(const fn of listeners.get(type)||[])fn(event)
    },
    append(...nodes){
      for(const n of nodes){n.parent=el;el.children.push(n)}
    },
    replaceChildren(...nodes){
      el.children=[];el.append(...nodes)
    },
    removeAttribute(name){delete el[name]},
    showModal(){el.open=true},
    close(){el.open=false},
    focus(){el._focused=true},
    decode(){return Promise.resolve()},
    getBoundingClientRect(){return {left:0,top:0,width:1000,height:800}},
    setPointerCapture(){},
    releasePointerCapture(){},
    closest(sel){
      if(extra.matches?.includes(sel))return el
      return el.parent?el.parent.closest(sel):null
    },
    ...extra
  }
  return el
}

function createHarness(){
  const ids=[
    'quickLookDialog','qlStage','qlImg','qlMsg','qlTitle','qlMeta','qlCounter',
    'qlPageWrap','qlPageInfo','qlPrevPage','qlNextPage','qlPrevItem','qlNextItem',
    'qlZoomOut','qlZoomReset','qlZoomIn','qlJump','qlClose','quickLookBtn','quickLookClaim',
    'auditDialog','extraDialog','historyDialog','historyRows','filter','redFilter'
  ]
  const map=new Map(ids.map(id=>[id,makeEl(id,id.endsWith('Dialog')?'dialog':id==='qlImg'?'img':'button')]))
  const windowListeners=new Map()
  const posts=[]
  const revoked=[]
  const shown=[]
  let openDialogs=[]
  let blobSeq=1

  const fileA={name:'a.pdf'}, fileB={name:'b.png'}, fileAtt={name:'att.pdf'}, fileClaim={name:'claim.pdf'}
  const bills=[
    {ready:true,file:fileA,pages:3,invoiceNo:'11111111',issueDate:'2026-04-01',total:'120.00',confirmed:true,red:[]},
    {ready:true,file:fileB,pages:1,invoiceNo:'22222222',issueDate:'2026-04-02',total:'50.00',confirmed:false,red:['单票异常']},
    {ready:true,noFile:true,file:{name:'手动录入 · 1'},pages:1,invoiceNo:'',issueDate:'',total:'',confirmed:false,red:[]}
  ]
  const attachments=[
    {file:fileAtt,attachment:'报销单附件'}
  ]

  const document={
    body:{dataset:{screen:'materials'}},
    documentElement:{},
    activeElement:null,
    contains(){return true},
    createElement(tag){return makeEl('',tag)},
    querySelectorAll(sel){
      if(sel==='dialog[open]')return openDialogs.filter(d=>d.open)
      return []
    }
  }
  const windowObj={
    _auditBills:[bills[1],bills[0]],
    _claimPdfFile:null,
    _historyRows:[
      {invoiceNo:'26000000000000000001',issueDate:'2026-08-04',fen:8600,work:{state:'待整理'},
       hasArchive:true,archiveDigest:'a'.repeat(64),archivePath:'2026年/12.24/化学试剂/26000000000000000001_试剂_86.00元.pdf',
       archiveName:'1-其他-86.00元.pdf',archiveCategory:'化学试剂',archivePages:2,archivePage:0},
      {invoiceNo:'99999999',issueDate:'2026-08-05',fen:1200,work:{state:'已提交'},hasArchive:false}
    ],
    _historySelected:0,
    addEventListener(type,fn){
      if(!windowListeners.has(type))windowListeners.set(type,[])
      windowListeners.get(type).push(fn)
    },
    dispatchKey(props){
      let prevented=false, stopped=false
      const ev={
        key:' ',code:'Space',repeat:false,ctrlKey:false,altKey:false,metaKey:false,shiftKey:false,
        isComposing:false,target:document.body,
        preventDefault(){prevented=true},
        stopPropagation(){stopped=true},
        ...props
      }
      for(const fn of windowListeners.get('keydown')||[])fn(ev)
      return {prevented,stopped}
    }
  }

  const ctx={
    $:id=>map.get(id),
    window:windowObj,
    document,
    URL:{
      createObjectURL(){return 'blob:mock-'+(blobSeq++)},
      revokeObjectURL(url){revoked.push(url)}
    },
    AbortController:globalThis.AbortController,
    bills,
    attachments,
    active:bills[0],
    page:0,
    claimDraft:{claim:'C-001'},
    visible:()=>true,
    fileLabel:b=>b.file.name+(b.sourcePage?' · 第 '+b.sourcePage+' / '+b.sourcePages+' 页':''),
    signedFen:s=>Math.round(Number(s||0)*100),
    yuan:n=>(n/100).toFixed(2),
    show(b){ctx.active=b;shown.push(b)},
    async post(path,file){
      posts.push({path,file})
      if(path==='/reference')return {json:async()=>({pages:4})}
      return {blob:async()=>({size:10})}
    }
  }
  const code=readFileSync(join(__dirname,'quicklook.js'),'utf8')
  vm.runInNewContext(code,ctx)
  return {ctx,map,windowObj,document,posts,revoked,shown,setOpenDialogs:d=>{openDialogs=d},files:{fileA,fileB,fileAtt,fileClaim}}
}

test('主工作区按空格打开/关闭预览，支持翻页、切换文件与缩放，关闭清理缓存',async()=>{
  const h=createHarness()
  const dlg=h.map.get('quickLookDialog')
  const r1=h.windowObj.dispatchKey({code:'Space',key:' '})
  assert.equal(r1.prevented,true)
  assert.equal(dlg.open,true)
  await new Promise(r=>setTimeout(r,20))
  assert.equal(h.map.get('qlTitle').textContent,'a.pdf')
  assert.equal(h.map.get('qlPageInfo').textContent,'第 1 / 3 页')
  assert.equal(h.map.get('qlCounter').textContent,'1 / 3')
  assert(h.posts.some(p=>p.path==='/preview?0'&&p.file===h.files.fileA))

  // 向右翻页
  h.windowObj.dispatchKey({code:'ArrowRight',key:'ArrowRight'})
  await new Promise(r=>setTimeout(r,20))
  assert.equal(h.map.get('qlPageInfo').textContent,'第 2 / 3 页')

  // 向下切换下一张发票，并同步主界面 active
  h.windowObj.dispatchKey({code:'ArrowDown',key:'ArrowDown'})
  await new Promise(r=>setTimeout(r,20))
  assert.equal(h.map.get('qlTitle').textContent,'b.png')
  assert.equal(h.shown.at(-1),h.ctx.bills[1])
  assert.equal(h.map.get('qlPageWrap').hidden,true)

  // 再向下切到无原件手动票，提示友好且不发 /preview
  const countBefore=h.posts.length
  h.windowObj.dispatchKey({code:'ArrowDown',key:'ArrowDown'})
  await new Promise(r=>setTimeout(r,10))
  assert.equal(h.posts.length,countBefore)
  assert.equal(h.map.get('qlImg').hidden,true)
  assert.match(h.map.get('qlMsg').textContent,/未附加原票/)

  // 缩放与重置
  h.windowObj.dispatchKey({code:'Equal',key:'+'})
  assert.equal(h.map.get('qlZoomReset').textContent,'125%')
  h.windowObj.dispatchKey({code:'Digit0',key:'0'})
  assert.equal(h.map.get('qlZoomReset').textContent,'100%')

  // 再按空格关闭并释放缓存 URL
  const rClose=h.windowObj.dispatchKey({code:'Space',key:' '})
  assert.equal(rClose.prevented,true)
  assert.equal(dlg.open,false)
  assert(h.revoked.length>0)
})

test('焦点在输入框或普通按钮时不误触空格，列表项按空格正常打开',()=>{
  const h=createHarness()
  const dlg=h.map.get('quickLookDialog')

  // 文本框内打空格不拦截
  const textInput=makeEl('i1','input',{type:'text'})
  assert.equal(h.windowObj.dispatchKey({target:textInput}).prevented,false)
  assert.equal(dlg.open,false)

  // 复选框按空格不拦截
  const checkbox=makeEl('c1','input',{type:'checkbox'})
  assert.equal(h.windowObj.dispatchKey({target:checkbox}).prevented,false)
  assert.equal(dlg.open,false)

  // 普通功能按钮按空格不拦截
  const confirmBtn=makeEl('confirm','button',{matches:['button,a,summary,[role="button"],input,textarea,select,label']})
  assert.equal(h.windowObj.dispatchKey({target:confirmBtn}).prevented,false)
  assert.equal(dlg.open,false)

  // 发票列表项按钮按空格则拦截并直接预览该发票
  const listBtn=makeEl('','button',{
    _qlBill:h.ctx.bills[1],
    matches:['button,a,summary,[role="button"],input,textarea,select,label','#list button']
  })
  const r=h.windowObj.dispatchKey({target:listBtn})
  assert.equal(r.prevented,true)
  assert.equal(dlg.open,true)
  assert.equal(h.map.get('qlTitle').textContent,'b.png')
})

test('附件弹窗自动查询多页 PDF 页数，体检弹窗支持按当前筛选列表预览与跳转',async()=>{
  const h=createHarness()
  const dlg=h.map.get('quickLookDialog')
  const extra=h.map.get('extraDialog')
  extra.open=true
  h.setOpenDialogs([extra])

  const row=makeEl('','div',{dataset:{extraIndex:'0'},matches:['#extraList .bar']})
  const r1=h.windowObj.dispatchKey({target:row})
  assert.equal(r1.prevented,true)
  await new Promise(r=>setTimeout(r,20))
  assert(h.posts.some(p=>p.path==='/reference'&&p.file===h.files.fileAtt))
  assert.equal(h.map.get('qlPageInfo').textContent,'第 1 / 4 页')
  h.windowObj.dispatchKey({code:'Escape',key:'Escape'})
  assert.equal(dlg.open,false)
  extra.open=false

  // 体检弹窗
  const audit=h.map.get('auditDialog')
  audit.open=true
  h.setOpenDialogs([audit])
  const auditBtn=makeEl('','button',{
    dataset:{auditIndex:'0'},
    matches:['button,a,summary,[role="button"],input,textarea,select,label','#auditRows button']
  })
  const r2=h.windowObj.dispatchKey({target:auditBtn})
  assert.equal(r2.prevented,true)
  await new Promise(r=>setTimeout(r,20))
  assert.equal(h.map.get('qlTitle').textContent,'b.png')
  assert.equal(h.map.get('qlJump').hidden,false)
  h.map.get('qlJump').onclick()
  assert.equal(dlg.open,false)
  assert.equal(audit.open,false)
  assert.equal(h.shown.at(-1),h.ctx.bills[1])
})

test('报销申请页加载申请单 PDF 后按空格可直接预览',async()=>{
  const h=createHarness()
  h.document.body.dataset.screen='claims'
  h.windowObj._claimPdfFile=h.files.fileClaim
  const r=h.windowObj.dispatchKey({})
  assert.equal(r.prevented,true)
  await new Promise(r=>setTimeout(r,20))
  assert.equal(h.map.get('qlTitle').textContent,'claim.pdf')
  assert.equal(h.map.get('qlPageInfo').textContent,'第 1 / 4 页')
})

test('发票管理页面按空格预览已归档原件，支持翻页、切换行及未归档提示',async()=>{
  const h=createHarness()
  const dlg=h.map.get('quickLookDialog')
  const hist=h.map.get('historyDialog')
  hist.open=true
  h.setOpenDialogs([hist])
  const tr0=makeEl('','tr',{dataset:{historyIndex:'0'},matches:['#historyRows tr']})
  const tr1=makeEl('','tr',{dataset:{historyIndex:'1'},matches:['#historyRows tr']})
  h.map.get('historyRows').append(tr0,tr1)

  // 编辑/删除按钮上按空格不误触预览
  const delBtn=makeEl('','button',{
    matches:['[data-ql-ignore]','button,a,summary,[role="button"],input,textarea,select,label','#historyRows tr']
  })
  assert.equal(h.windowObj.dispatchKey({target:delBtn}).prevented,false)
  assert.equal(dlg.open,false)

  // 选中台账行按空格打开 QuickLook 并请求 /archive/preview
  const r=h.windowObj.dispatchKey({target:tr0})
  assert.equal(r.prevented,true)
  assert.equal(dlg.open,true)
  await new Promise(r=>setTimeout(r,20))
  assert.equal(h.map.get('qlTitle').textContent,'1-其他-86.00元.pdf')
  assert.equal(h.map.get('qlPageInfo').textContent,'第 1 / 2 页')
  const req=h.posts.find(p=>p.path==='/archive/preview')
  assert(req,'expected /archive/preview request')
  assert.deepEqual(JSON.parse(req.file),{digest:'a'.repeat(64),page:0})

  // 向下切换到未归档记录
  h.windowObj.dispatchKey({code:'ArrowDown',key:'ArrowDown'})
  await new Promise(r=>setTimeout(r,20))
  assert.equal(h.windowObj._historySelected,1)
  assert.equal(tr1.classList.contains('qlRowSelected'),true)
  assert.equal(h.map.get('qlImg').hidden,true)
  assert.match(h.map.get('qlMsg').textContent,/尚未关联本机归档原件/)
})
