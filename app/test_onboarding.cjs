const {test}=require('node:test')
const assert=require('node:assert/strict')
const {readFileSync}=require('node:fs')
const {join}=require('node:path')
const vm=require('node:vm')

function makeEl(id,tag='div'){
  const listeners=new Map()
  const el={
    id,tagName:tag.toUpperCase(),className:'',textContent:'',hidden:false,disabled:false,
    open:false,checked:false,children:[],
    setAttribute(){},
    matches(){return false},
    addEventListener(type,fn){
      if(!listeners.has(type))listeners.set(type,[])
      listeners.get(type).push(fn)
    },
    append(...nodes){
      for(const n of nodes){
        if(n&&n._isFrag)el.children.push(...n.children)
        else el.children.push(n)
      }
    },
    replaceChildren(...nodes){el.children=[];el.append(...nodes)},
    showModal(){el.open=true},
    close(){el.open=false},
    focus(){}
  }
  return el
}

function harness(){
  const ids=[
    'onboardingDialog','obBadge','obTitle','obLead','obBody','obDots','obPrefBox',
    'obNote','obPrev','obNext','obClose','obNextHide','obNextShow','onboardingBtn'
  ]
  const map=new Map(ids.map(id=>[id,makeEl(id)]))
  const apiCalls=[], messages=[]
  const ctx={
    $:id=>map.get(id),
    document:{
      createDocumentFragment(){return {_isFrag:true,children:[],append(...n){this.children.push(...n)}}},
      createElement(tag){return makeEl('',tag)},
      querySelector(){return null}
    },
    message(m){messages.push(m)},
    async api(path,payload){
      apiCalls.push({path,payload:{...payload}})
      return payload
    }
  }
  const src=readFileSync(join(__dirname,'onboarding.js'),'utf8')
  vm.runInNewContext(src+'\nglobalThis.__ob=onboarding;',ctx)
  return {ob:ctx.__ob,map,apiCalls,messages}
}

test('首次启动自动弹出分步引导，最后一页选择并记住下次不再弹出',async()=>{
  const h=harness()
  const dlg=h.map.get('onboardingDialog')
  h.ob.sync({showOnStart:true})
  assert.equal(dlg.open,true)
  assert.equal(h.map.get('obPrefBox').hidden,true)
  assert.equal(h.map.get('obPrev').disabled,true)

  // 逐步走到最后一页
  for(let i=0;i<h.ob.stepCount-1;i++){
    h.map.get('obNext').onclick()
  }
  assert.equal(h.map.get('obPrefBox').hidden,false)
  assert.equal(h.map.get('obNextHide').checked,true)
  assert.equal(h.map.get('obNextShow').checked,false)

  // 点击完成并保存偏好
  await h.map.get('obNext').onclick()
  assert.equal(dlg.open,false)
  assert.deepEqual(h.apiCalls,[{path:'/onboarding',payload:{showOnStart:false}}])
  assert.equal(h.ob.showOnStart,false)
  assert.match(h.messages[0],/不再自动弹出/)
})

test('当已记住不弹出时启动不自动打开，手动打开可改回下次继续弹出',async()=>{
  const h=harness()
  const dlg=h.map.get('onboardingDialog')
  h.ob.sync({showOnStart:false})
  assert.equal(dlg.open,false)

  // 点击顶部“引导说明”重新打开
  h.map.get('onboardingBtn').onclick()
  assert.equal(dlg.open,true)
  assert.equal(h.map.get('obNextHide').checked,true)

  // 跳到最后一页，改选“下次继续弹出”并保存
  h.map.get('obDots').children.at(-1).onclick()
  assert.equal(h.map.get('obPrefBox').hidden,false)
  h.map.get('obNextHide').checked=false
  h.map.get('obNextShow').checked=true
  await h.map.get('obNext').onclick()
  assert.equal(dlg.open,false)
  assert.deepEqual(h.apiCalls,[{path:'/onboarding',payload:{showOnStart:true}}])
  assert.equal(h.ob.showOnStart,true)
  assert.match(h.messages[0],/继续显示/)
})
