// Step-by-step onboarding walkthrough with persistent startup preference in SQLite.
const onboarding=(()=>{
  const dlg=$('onboardingDialog')
  const badgeEl=$('obBadge'), titleEl=$('obTitle'), leadEl=$('obLead')
  const bodyEl=$('obBody'), dotsEl=$('obDots'), prefBox=$('obPrefBox')
  const noteEl=$('obNote'), prevBtn=$('obPrev'), nextBtn=$('obNext'), closeBtn=$('obClose')
  const radioHide=$('obNextHide'), radioShow=$('obNextShow')

  const steps=[
    {
      tag:'第 1 步 · 认识工作台',
      title:'欢迎使用本地课题组报销工具',
      lead:'所有发票识别、台账记录与文件整理都在本机离线完成，不上传云端。',
      points:[
        ['四大功能模块','顶部可在「工作台」「材料出入库」「报销单登记」「发票管理」「报销指南」和「学校配置」之间自由切换，切换页面不会丢失当前编辑。'],
        ['本校规则配置','如用于其他高校（或使用中性通用版），点顶部「学校配置」填写学校名称、抬头别名与标准税号，配置本校经费前缀、附件清单，上传指南 PDF 与出入库模板，或一键导入学校配置包（.zip）。'],
        ['数据安全独立','台账保存在「docs/data」，发给他人时请使用干净的安装包，不要直接转发使用过的工作目录。']
      ]
    },
    {
      tag:'第 2 步 · 导入与自动归档',
      title:'批量导入发票，并按当天日期与名目自动整理',
      lead:'进入「材料出入库」，拖入 PDF、JPG、PNG 等文件或整个文件夹即可开始离线识别。',
      points:[
        ['多格式离线识别','支持电子发票 PDF、扫描件和照片（中文 OCR + 数电票二维码辅助核对），也可点击「手动录入发票」并附原件对照。'],
        ['自动归档整理','每次导入的原件会自动整理到主目录「发票/年份/月.日/名目/」文件夹中（如 发票/2026年/12.24/普通材料/），同内容文件自动去重不重复拷贝。'],
        ['分类联动归位','在「报销登记」中调整单张发票的费用分类后，已归档的原件会自动移动到当天对应的新名目子文件夹。']
      ]
    },
    {
      tag:'第 3 步 · 核对与空格快览',
      title:'快速核对明细、标红原因与高清原件预览',
      lead:'左侧选票、中间看原件、右侧改明细；标红项会明确列出原因与指南依据。',
      points:[
        ['一键空格快览','在发票列表、发票管理、附件与未识别页、报销前体检及已导入申请单中，未打字时按「空格键」即可弹出或关闭高清预览。'],
        ['预览快捷操作','预览窗口支持 ← / → 翻页、↑ / ↓ 切换上一份或下一份文件、鼠标滚轮缩放、双击放大及拖拽平移，按空格或 Esc 关闭。'],
        ['自动记忆习惯','修改后的商品简称和费用分类会自动记住，下次导入同品名同型号商品时自动套用。']
      ]
    },
    {
      tag:'第 4 步 · 登记、导出与同步',
      title:'完成报销登记、导出材料单与追踪进度',
      lead:'确认无误后一键生成出入库 Word，并持续管理整笔报销的提交、退回与到账状态。',
      points:[
        ['体检与导出 Word','点击右上角「体检与导出」筛选待复核、标红或临期票据，核对通过后导出材料出入库单 Word。'],
        ['报销单登记与退单追踪','在「报销单登记」导入学校财务系统已生成的报销单 PDF（或手动登记），可批量同步本机进度与退单记录；正式提交仍需在校方财务系统完成。'],
        ['Excel 清单关联','在工作台或发票管理点「关联 Excel 清单」，自动将本地收票与报销进度同步到课题组账目明细，写入前自动备份。']
      ]
    },
    {
      tag:'第 5 步 · 开始使用',
      title:'准备就绪，设置下次启动是否显示本引导',
      lead:'常用快捷键：空格（快览原件） · Ctrl + Enter（确认并继续） · Alt + ← / →（切票）。',
      points:[
        ['随时重新查看','之后任何时候点击顶部导航栏的「引导说明」，都可以再次打开本分步指引并修改下方选项。'],
        ['先试 3~5 张票','建议先拖入几张常用发票熟悉流程，核对名称、税号与红黄提示后再大批量整理。']
      ],
      final:true
    }
  ]

  let index=0, showOnStart=true, autoChecked=false, saving=false

  function renderDots(){
    const frag=document.createDocumentFragment()
    steps.forEach((s,i)=>{
      const dot=document.createElement('button')
      dot.type='button'
      dot.className='obDot'+(i===index?' active':i<index?' done':'')
      dot.setAttribute('aria-label','跳到第 '+(i+1)+' 步：'+s.title)
      dot.setAttribute('aria-current',i===index?'step':'false')
      dot.onclick=()=>{index=i;render()}
      frag.append(dot)
    })
    dotsEl.replaceChildren(frag)
  }

  function render(){
    const step=steps[index]
    const last=index===steps.length-1
    badgeEl.textContent=step.tag+'（'+(index+1)+' / '+steps.length+'）'
    titleEl.textContent=step.title
    leadEl.textContent=step.lead
    const list=document.createDocumentFragment()
    for(const [head,desc] of step.points){
      const card=document.createElement('div')
      card.className='obCard'
      const strong=document.createElement('strong')
      strong.textContent=head
      const p=document.createElement('p')
      p.textContent=desc
      card.append(strong,p)
      list.append(card)
    }
    bodyEl.replaceChildren(list)
    prefBox.hidden=!last
    prevBtn.disabled=index===0||saving
    nextBtn.disabled=saving
    nextBtn.textContent=last?(saving?'保存中…':'完成并记住选择'):'下一步 →'
    renderDots()
  }

  function syncRadios(preferHideDefault=false){
    const nextShow=preferHideDefault?false:showOnStart
    radioShow.checked=!!nextShow
    radioHide.checked=!nextShow
  }

  function open(startStep=0,fromAuto=false){
    index=Math.max(0,Math.min(steps.length-1,startStep))
    noteEl.textContent=''
    // On first-time automatic launch, default the final radio to "stop showing next time"
    // so finishing the tour naturally avoids nagging unless the user chooses to keep it.
    syncRadios(fromAuto&&showOnStart)
    render()
    if(!dlg.open)dlg.showModal()
    nextBtn.focus({preventScroll:true})
  }

  async function finish(){
    const nextShow=!!radioShow.checked
    saving=true
    noteEl.textContent=''
    render()
    try{
      const saved=await api('/onboarding',{showOnStart:nextShow})
      showOnStart=!!saved.showOnStart
      dlg.close()
      message(showOnStart?'已记住：下次启动将继续显示引导说明。':'已记住：下次启动不再自动弹出引导说明，可随时点顶部“引导说明”查看。')
    }catch(err){
      noteEl.textContent='保存偏好失败：'+(err.message||'请重试')
    }finally{
      saving=false
      if(dlg.open)render()
    }
  }

  function sync(pref){
    if(pref&&typeof pref.showOnStart==='boolean'){
      showOnStart=pref.showOnStart
    }
    if(!autoChecked){
      autoChecked=true
      if(showOnStart&&!document.querySelector('dialog[open]')){
        open(0,true)
      }
    }
  }

  prevBtn.onclick=()=>{if(index>0){index--;render()}}
  nextBtn.onclick=()=>{
    if(index<steps.length-1){index++;render()}
    else return finish()
  }
  closeBtn.onclick=()=>{if(!saving)dlg.close()}
  dlg.addEventListener('cancel',e=>{if(saving)e.preventDefault()})
  dlg.addEventListener('keydown',e=>{
    if(!dlg.open||saving)return
    if(e.target.matches('input[type=radio]'))return
    if(e.key==='ArrowLeft'&&index>0){e.preventDefault();index--;render()}
    else if(e.key==='ArrowRight'&&index<steps.length-1){e.preventDefault();index++;render()}
  })
  if($('onboardingBtn'))$('onboardingBtn').onclick=()=>open(0,false)

  return {
    open,
    sync,
    get showOnStart(){return showOnStart},
    get stepCount(){return steps.length}
  }
})()
