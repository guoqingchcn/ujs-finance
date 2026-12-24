// Two-layer university reimbursement rules engine:
// Layer 1 (always active): configurable thresholds, deadlines, approvals, quotas & requiredDocs.
// Layer 2 (only when schoolRules.builtinRules === true): UJS-specific rules, prefixes & page citations.
// Payment, purchase and tax-inclusive invoice totals are separate inputs;
// seller/day aggregates never determine a payment rule.
const expenseKinds=['普通材料','化学试剂','仪器设备','维修服务','测试加工','委托业务','家具','软件','印刷','图书','出版','论文发表','知识产权及论文服务','餐饮','住宿','差旅交通','差旅参会','因公出境','会议','培训','劳务酬金','运费配送','其他费用']
const fundingOptions=['科研经费','纵向科研','横向科研','非科研经费','学校接待专项','事业经费','自筹经费']
const paymentOptions=['学校对公转账','公务卡','其他非现金','现金']
const purchaseOptions=['直接采购','网上商城','合同采购']
const mealOptions=['加班工作餐','公务接待','同城公务接待','业务接待','同城业务接待','工作简餐','外宾接待','其他餐费']
const materialKinds=['普通材料','化学试剂']
const travelKinds=['住宿','差旅交通','差旅参会']
const procurementKinds=[...materialKinds,'仪器设备','测试加工','委托业务','家具','印刷','图书','出版']
const UJS_RESEARCH_PREFIXES=['16','17','18','81','82','83','84','85']
const UJS_CENTRAL_PREFIXES=['160','161','162','81']
const UJS_VERTICAL_FUEL_PREFIXES=['160','161','162','163','164','171','172','81','82','83','85']

function localISO(){
  const d=new Date()
  return new Date(d-d.getTimezoneOffset()*60000).toISOString().slice(0,10)
}
function datePlusMonths(date,n){
  const [y,m,d]=date.split('-').map(Number)
  const last=new Date(Date.UTC(y,m+n,0)).getUTCDate()
  return new Date(Date.UTC(y,m+n-1,Math.min(last,d))).toISOString().slice(0,10)
}
function matchFundPrefix(fund,configured,ujsFallback){
  const val=String(fund||'').trim()
  if(!val)return false
  if(Array.isArray(configured)){
    return configured.some(p=>p&&val.startsWith(String(p)))
  }
  if(schoolRules.builtinRules&&schoolName==='江苏大学'){
    return ujsFallback.some(p=>val.startsWith(p))
  }
  return false
}
const researchNo=s=>matchFundPrefix(s,schoolRules.researchFundPrefixes,UJS_RESEARCH_PREFIXES)
const centralNo=s=>matchFundPrefix(s,schoolRules.centralFundPrefixes,UJS_CENTRAL_PREFIXES)
const verticalFuelNo=s=>matchFundPrefix(s,schoolRules.centralFundPrefixes,UJS_VERTICAL_FUEL_PREFIXES)
const monthLabel=n=>n===12?'一年':n+' 个月'
const schoolFormName=(suffix,builtin)=>{
  if(!builtin)return suffix
  return schoolName?schoolName+suffix:suffix
}
const guideWork=(b,w)=>({ticket:b.ticket||'',...b.defaults,...w})

function guideCheck(b,work=b.work||{},today=localISO()){
  const builtin=!!schoolRules.builtinRules
  const w=guideWork(b,work), items=billItems(b), kinds=kindsOf(b,w)
  const has=(...ks)=>ks.some(k=>kinds.includes(k))
  const text=items.map(r=>[r.source,r.originalName,r.name].join(' ')).join(' ')
  const total=b.fen??signedFen(b.total)
  const research=researchNo(w.fund)
  const channel=w.channel||(research?'科研经费':'')
  const sci=['科研经费','纵向科研','横向科研'].includes(channel)
  const cost=cents(w.cost||'0')||total, pay=cents(w.singlePay||'0')
  const basis=w.cost?'单笔业务':'票面暂估'
  const docs=new Set(), red=[], tips=[], extra=[]
  const doc=(...labels)=>labels.forEach(x=>docs.add(x))
  const cite=p=>builtin&&p?'〔指南第'+p+'页〕':''
  const warn=(p,msg)=>red.push(msg+cite(p))
  const tip=(p,msg)=>tips.push(msg+cite(p))
  const request=(p,label)=>{doc(label);if(!w.docs?.[label])warn(p,'需补核对「'+label+'」。')}
  const result={red,tips,extra,deadline:'',dueSoon:false,overdue:false,channel,docs:[],missing:[]}

  if(!builtin){
    tips.push('已关闭内置江苏大学细则，当前按本校自定义规则与附件清单预检，其余要求请对照本校指南人工核对。')
  }

  // Layer 1: Custom requiredDocs always apply.
  const customDocs=schoolRules.requiredDocs||{}
  for(const kind of kinds){
    const labels=customDocs[kind]
    if(labels?.length)doc(...labels)
  }

  if(b.credit||total<0||w.state==='已红冲'){
    tip(4,'请先核实原票、红冲及实际支付情况。')
    result.docs=[...docs]
    result.missing=result.docs.filter(key=>!w.docs?.[key])
    return result
  }

  // Layer 1: Date sanity & configurable deadlines (0 disables the corresponding deadline).
  const event=has('餐饮','会议','培训'), travel=has(...travelKinds)
  const submitted=['已提交','已报销'].includes(w.state)
  const ref=submitted?(validDate(w.submitted)?w.submitted:''):today
  if(validDate(w.submitted)&&w.submitted<b.issueDate)warn(4,'提交日期早于开票日，请核对登记日期。')
  if(submitted&&!ref)tip(4,'缺提交日期，无法判断提交时是否超期。')
  if(submitted&&ref>today)warn(4,'已提交记录的提交日期晚于今天，请核对。')
  const evMonths=schoolRules.eventDeadlineMonths||0
  const invMonths=schoolRules.invoiceDeadlineMonths||0
  const hardMonths=schoolRules.travelHardDeadlineMonths||0
  if(event&&travel)tip(4,'同票涉及差旅和活动，请先按实际报销业务核实时效。')
  else if(has('因公出境')){
    if(builtin)tip(16,'按任务批件及批准的出入境日期人工核对，机票需附登机牌。')
  }else if(!kinds.length)tip(4,'缺少费用类别，请补录后再核对时效。')
  else{
    const anchor=event||travel?w.eventEnd:b.issueDate
    const label=travel?'出差归校日':event?'活动或用餐结束日':'开票日'
    const activeMonths=event||travel?evMonths:invMonths
    if(activeMonths>0){
      if(!validDate(anchor)){
        if(event||travel)tip(4,'请补录'+label+'，不能用开票日推算 '+evMonths+' 个月期限。')
      }else if(event&&has('餐饮')&&(!w.meal||w.meal==='其他餐费')&&!has('会议','培训')){
        tip(4,'请确认餐费具体用途和适用期限。')
      }else{
        const limit=datePlusMonths(anchor,activeMonths)
        const hard=travel&&hardMonths>0?datePlusMonths(anchor,hardMonths):limit
        result.deadline=travel
          ?'归校后 '+evMonths+' 个月 '+limit+(hard&&hard!==limit?' · 最迟 '+hard:'')
          :(event?'活动后 '+evMonths+' 个月 ':'开票后 '+monthLabel(invMonths)+' ')+limit
        if(ref&&hard&&ref>hard){
          result.overdue=true
          warn(travel?'4、7':'4',label+' '+anchor+'，'+(travel?'已超过 '+hardMonths+' 个月上限':event?'已超过 '+evMonths+' 个月期限':'已超过 '+monthLabel(invMonths)+'有效期')+'，截止 '+hard+'。')
        }else if(ref&&travel&&hard&&ref>limit){
          warn('4、7','归校已超 '+evMonths+' 个月，需书面说明并经部门或项目负责人批准，最迟 '+hard+'。')
          doc('差旅逾期书面说明及负责人批准')
        }else if(ref===today&&!submitted&&ref<=limit&&Date.parse(limit)-Date.parse(today)<=30*86400000){
          result.dueSoon=true
          extra.push('距期限不超过 30 天，请尽快办理。')
        }
        if((event||travel)&&ref&&submitted&&ref<anchor)tip(4,'结束日晚于提交日期，请核实活动及提交日期。')
      }
    }else if(builtin){
      if(event||travel)tip(4,'请按本校指南核对活动或差旅报销期限。')
      else tip(4,'请按本校指南核对发票报销期限。')
    }
  }

  // Layer 2: UJS-specific ticket / appointment form rules.
  if(builtin){
    if(w.ticket==='电子发票')doc('预约报销系统电子发票认证')
    else if(w.ticket==='纸质增值税专票')doc('发票联和抵扣联')
    else if(w.ticket==='外文票据')doc('主要条款中文翻译','支付凭证')
    else if(w.ticket==='纸票遗失')doc('盖发票专用章的存根联或记账联复印件','遗失说明及项目负责人审批、财务处加签')
    else if(!w.ticket)tip(4,'核对票据类型。电子发票须在预约系统认证，纸质增值税专票须交两联。')
    if(w.ticket?.startsWith('纸质'))tip(4,'核对监制章和发票专用章，交通票据按例外处理。')
    if(items.some(r=>!r.name||r.qty===''||r.amount===''))tip(4,'部分品名、数量或金额未识别，核对原票要素及单价。服务票不要虚填数量。')
    if(has(...materialKinds,'仪器设备','测试加工','维修服务')){
      doc('普通业务预约单（经办人、验收人、审批人签字）')
    }else if(has('劳务酬金'))doc('酬金预约单')
    else if(travel)doc('差旅预约报销单')
    else doc('网上预约并打印预约单')
  }

  // Layer 1: Configurable settlement threshold & payment checks (thresholdFen === 0 disables threshold alerts).
  if(w.payment==='现金')warn(5,'报销款项应无现金结算，请核实付款方式。')
  if(w.payment==='公务卡')doc('公务卡付款记录（POS 消费单）')
  const threshold=schoolRules.thresholdFen||0
  if(threshold>0&&pay>=threshold){
    if(!w.payment)tip(5,'单笔支付已达 '+yuan(threshold)+' 元，请确认是否学校对公转账。')
    else if(w.payment!=='学校对公转账'){
      const key=w.payment==='公务卡'?'公务卡付款记录（POS 消费单）':'支付凭证'
      doc(key)
      if(!w.docs?.[key])warn(5,'单笔支付 '+yuan(pay)+' 元，未走学校对公转账，请提供支付记录。')
      else tip(5,'单笔支付已达 '+yuan(threshold)+' 元，已登记非对公支付记录，请核实原件。')
    }
  }else if(threshold>0&&!pay&&total>=threshold)tip(5,'请登记单笔支付金额及方式。单笔达到 '+yuan(threshold)+' 元应由学校对公转账，其他方式须提供支付记录。')
  else if(w.payment==='公务卡'&&!w.docs?.['公务卡付款记录（POS 消费单）'])tip(5,'公务卡结算请提供付款记录。')

  // Layer 1: Configurable research / labor approval thresholds.
  if(research&&channel&&!sci)warn('17–20','经费编号符合科研前缀，所选经费类型为非科研，请核对。')
  if(channel==='纵向科研'&&schoolRules.researchApprovalFen>0&&cost>=schoolRules.researchApprovalFen)
    request(5,'纵向科研大额支出的二级单位分管领导或授权审批人加签')
  if(builtin&&channel==='科研经费'&&((schoolRules.researchApprovalFen>0&&cost>=schoolRules.researchApprovalFen)||has('劳务酬金','餐饮','住宿','差旅交通')))
    tip(5,'请进一步选择纵向或横向科研，以核对对应审批和支出标准。')
  if(channel==='横向科研'&&has('劳务酬金')&&schoolRules.horizontalLaborApprovalFen>0&&cost>=schoolRules.horizontalLaborApprovalFen)
    request(5,'横向劳务或专家咨询大额支出的二级单位加签')
  if(builtin&&has('劳务酬金'))tip(5,'通过酬金系统预约，填写职称、单位、劳务事项和时间。')

  // Layer 2: UJS material / service / equipment / publishing statutory guidance.
  if(builtin&&has(...materialKinds)){
    const bulk=items.some(r=>materialKinds.includes(kindOf(r,w))&&
      (/一批|清单见|见清单|详见|见附件|附清单/.test([r.source,r.originalName,r.name].join(''))||r.unit==='批'))
    if(bulk){
      doc('销货单位加盖专用章的购货清单')
      tip(18,'疑似批量购货。发票未列明细时需盖章购货清单，按实际明细填出入库单。')
    }else doc('购货清单')
    if(has('普通材料'))doc('材料出入库单')
    if(has('化学试剂')){
      doc('学校平台出入库单')
      tip(18,'请核对是否属于危险化学品，危化品由危险化学品中心归口管理。')
    }
    if(/实验动物|实验小鼠|实验大鼠/.test(text))doc('实验动物中心盖章')
    if(threshold>0&&items.some(r=>materialKinds.includes(kindOf(r,w))&&r.amount&&r.qty>0&&cents(r.amount)>=threshold*Number(r.qty)))
      tip(23,'材料中有单价达到 '+yuan(threshold)+' 元的项目，请核对是否为耐用期一年以上的专用设备。')
  }
  if(builtin&&has('维修服务')){
    doc('维修明细','维修验收记录')
    extra.push('维修明细和验收记录为课题组建议材料。维修费不套用材料采购金额档。')
  }
  if(builtin&&has('测试加工'))doc('测试化验报告或加工清单')
  if(builtin&&has('委托业务')){
    doc('委托业务明细清单')
    if(/视频|课件/.test(text))tip(20,'宣传视频、课件符合无形资产条件时另附无形资产入库单。')
  }
  if(builtin&&has('仪器设备')){
    tip('23–24','专用设备核对单价是否满 '+yuan(threshold||100000)+' 元且耐用期一年以上。校管经费请核实设备处办理或备案要求。')
    if(w.equipment==='进口设备')tip(24,'进口设备由设备处统一处理采购及报销。')
    else if(w.equipment==='退税设备'){
      doc('固定资产直接入库单原件及复印件','专票两联及相关原始单据','合同两份（至少一份原件）','设备照片复印件')
    }else doc('固定资产入库单')
  }

  // Layer 1: Furniture & software configurable asset thresholds.
  if(has('家具')){
    if(schoolRules.furnitureAssetFen>0){
      doc(cost<schoolRules.furnitureAssetFen?'固定资产直接入库单':'固定资产入库单')
    }
    if(builtin)tip(25,'核对家具固定资产入库门槛、耐用同类批量购置及新建或大型改造项目要求。')
  }
  if(builtin&&has('印刷'))doc('印刷清单')
  if(builtin&&has('图书')){
    doc('图书清单',w.books==='集中政治学习宣传'?'图书领用清单':'图书固定资产入库单')
  }
  if((has('软件')||has('知识产权及论文服务')&&/软件/.test(text))&&schoolRules.softwareAssetFen>0&&cost>=schoolRules.softwareAssetFen){
    doc('无形资产登记')
    tip('22、24','请核对软件金额与无形资产登记要求。')
  }
  if(builtin&&has('论文发表')){
    if(w.language==='外文')doc('境外 invoice 或 receipt','录用通知及中文简译','支付记录及当日中行汇率或人民币信用卡账单')
    else if(w.language==='中文')doc('录用通知或期刊封面、目录复印件和文章首页')
    else tip(22,'请选择论文语种以核对录用、翻译和支付材料。')
    if(w.firstAuthor==='是')request(22,'项目负责人为第一作者的学院分管领导或授权审批人加签')
    else if(!w.firstAuthor)tip(22,'项目负责人为第一作者时须学院加签。')
  }
  if((builtin||Array.isArray(schoolRules.centralFundPrefixes)&&schoolRules.centralFundPrefixes.length>0)
     &&centralNo(w.fund)&&/润色|编审|查重|语法修改|专利维护|专利年费/.test(text))
    warn(22,'受限经费项目疑似受限支出，请核对直接费用科目及专利与项目的相关性。')
  if(builtin&&w.social==='是'&&has('论文发表','出版'))warn(22,'在研国家社科类项目不得列支版面费、出版费。')
  if(builtin&&has('运费配送'))doc('订单或运单')
  if(builtin&&has('其他费用'))doc('业务说明及明细')
  if(kinds.length>1)extra.push('混合费用请分别核对业务金额、报销类别和附件。')

  // Layer 1: 5-tier configurable procurement thresholds.
  if(has(...procurementKinds)){
    const directMin=schoolRules.directApprovalFen||0
    const nonResContract=schoolRules.contractFen||0
    const resContract=schoolRules.researchContractFen||0
    const resMandatory=schoolRules.researchMandatoryContractFen||0
    const instrMandatory=schoolRules.instrumentContractFen||0
    if(!w.cost&&directMin>0&&cost>=directMin)
      extra.push('采购档次按票面暂估。合并采购或分次付款时请登记实际单笔业务金额。')
    if(builtin&&!channel&&kinds.some(k=>procurementKinds.includes(k)&&k!=='家具'))
      tip('17–25','请选经费类型或填写科研项目号，暂不判定科研与非科研采购档次。')
    if(builtin&&!w.purchase)tip('17–25','网上商城采购需核对采购订单，请补选采购方式。')
    const pages={普通材料:'17–18',化学试剂:'17–18',测试加工:'19',委托业务:'20',仪器设备:'23–24',家具:'25',印刷:'21',图书:'21',出版:'21'}
    for(const k of kinds.filter(k=>procurementKinds.includes(k))){
      if(k==='仪器设备'&&['进口设备','退税设备'].includes(w.equipment))continue
      const paper=['印刷','图书','出版'].includes(k)
      const mall=!paper&&w.purchase==='网上商城'
      if(!channel&&k!=='家具'){
        const commonThreshold=paper?resContract:k==='仪器设备'?instrMandatory:resMandatory
        if(commonThreshold>0&&cost>=commonThreshold)request(pages[k],'采购合同')
        else if(mall)doc('网上商城采购订单')
        continue
      }
      const isSciProc=sci&&k!=='家具'
      const contract=isSciProc?resContract:nonResContract
      const mandatory=paper?contract:(k==='仪器设备'&&isSciProc?instrMandatory:resMandatory)
      const approval='二级单位分管采购负责人审批的直接采购审批表'
      let need=''
      if(mandatory>0&&cost>=mandatory)need='采购合同'
      else if(mall)need='网上商城采购订单'
      else if(contract>0&&cost>=contract)need=w.purchase?'采购合同':'采购合同或网上商城采购订单'
      else if(!isSciProc&&directMin>0&&cost>=directMin&&k!=='出版')
        need=paper||w.purchase==='直接采购'?approval:w.purchase==='合同采购'?'采购合同':'直接采购审批表或网上商城采购订单'
      if(need){
        doc(need)
        const warnMin=isSciProc?contract:(directMin||contract)
        if(!w.docs?.[need]&&warnMin>0&&cost>=warnMin)
          warn(pages[k],k+'（'+basis+' '+yuan(cost)+' 元）请核对'+need+'。')
      }
    }
  }

  // Layer 1 + 2: Travel & rental contract.
  if(travel){
    if(builtin){
      doc('完整往返行程及住宿等原始凭证')
      tip('6–8','一事一报，差旅中的参会或培训费随本次报销。行程不完整需说明及负责人加签，按本校差旅补助天数上限核对。')
      if(channel==='横向科研')tip(6,'横向科研在预算额度内据实报销交通及住宿，核实预算额度。')
      else if(channel==='纵向科研')tip(6,'非校设纵向科研的交通及住宿标准可按学校规定职级核对。')
      if(has('差旅交通')){
        tip(7,'市内交通包干补助与凭票实报二选一，伙食与交通补助标准请按本校差旅管理办法核对。')
      }
      if(has('住宿')){
        if(w.nights==='未列明')doc('住宿清单')
        tip('7、9–15','住宿票未列天数需明细。平台开票核对住宿人、入住及离店时间或订单截图，按地区、职级和旺季核限额。')
      }
      if(/飞机|航空|机票/.test(text))doc('机票发票或电子行程单及登机牌')
      if(has('差旅参会'))doc('会议或培训通知')
      if(w.owner&&w.owner===w.handler)tip(7,'如为项目负责人本人出差，请核对学院分管领导或授权审批人审批。')
    }
    if(has('差旅交通')&&w.traffic==='同时申领')warn(7,'同一时段市内交通包干补助与实报不可同时领取，请核实机场专线等例外。')
    if(/租车|车辆租赁/.test(text)&&!/出租车/.test(text)){
      if(builtin)tip(8,'校外租车核对盖章明细、对公转账'+(schoolRules.rentalContractFen>0?'，满 '+yuan(schoolRules.rentalContractFen)+' 元附合同。':'。')+'校内租车附派车单。')
      if(w.rental==='校外租车'){
        if(builtin)doc('校外租车盖章明细清单')
        if(schoolRules.rentalContractFen>0&&cost>=schoolRules.rentalContractFen)request(8,'租车合同')
      }else if(w.rental==='校内租车')doc(schoolFormName('派车单',builtin))
    }
    if(builtin&&/燃油|汽油|柴油/.test(text)&&(channel==='纵向科研'||verticalFuelNo(w.fund)))
      warn(8,'纵向科研经费一般不得列支交通燃油费。')
  }
  if(builtin&&has('因公出境')){
    doc('出访批件原件','因公出国（境）任务申请表原件','任务和预算审批意见表原件')
    tip(16,'核对预算经费号、消费记录和换汇凭证，国际会议附正式邀请函，公派留学另附管理表。')
  }

  // Layer 1 + 2: Catering & configurable meal limits / reception approval.
  if(has('餐饮')){
    const meal=w.meal||'', official=meal.includes('公务接待')
    const business=meal.includes('业务接待')||meal==='工作简餐'
    const limits={'加班工作餐':schoolRules.overtimeMealFen||0,'公务接待':schoolRules.officialMealFen||0,
      '同城公务接待':schoolRules.localOfficialMealFen||0,'业务接待':schoolRules.businessMealFen||0,
      '同城业务接待':schoolRules.localBusinessMealFen||0,'工作简餐':schoolRules.simpleMealFen||0}
    const limit=meal==='外宾接待'?guestLimits[w.guestMeal]:limits[meal]
    const meals=cents(w.mealCost||'0')||(kinds.length===1?total:0)
    const mealPage=official?26:business?'27–28':meal==='外宾接待'?29:31
    if(builtin&&(!meal||meal==='其他餐费'))tip('26–31','餐饮发票请先核实用途、经费渠道、用餐日期与人数。不要用票面数量代替人数。')
    if(meal==='加班工作餐'){
      if(builtin){
        doc('加班工作餐审批表','加班人员名单')
        tip(31,(schoolRules.overtimeMealFen>0?'每人每次最多 '+yuan(schoolRules.overtimeMealFen)+' 元，':'')+'一事一报。仅限允许列支的日常经费或横向科研经费。食堂汇总按首次用餐日计算。')
        if(channel==='纵向科研'||channel==='学校接待专项')warn(31,'所选经费渠道不在加班工作餐允许范围内。')
      }
    }
    if(official||business){
      if(builtin){
        doc(official?schoolFormName('公务接待清单',true):schoolFormName('业务接待清单',true),'接待来函或邀请函及事前审批')
      }
      if(official){
        if(builtin){
          tip(26,'学校接待专项列支，单位主要负责人事前加签并署时，接待清单须按学校规定签批。')
          if(sci)warn(26,'公务接待应使用学校预算接待费专项，请核对经费渠道。')
        }
      }else{
        if(builtin){
          tip('27–28','业务接待用接待费专项或横向经费，先审批后接待，工作简餐和工作人员餐票单列。')
          if(channel==='纵向科研')warn(27,'业务接待应使用接待费专项或横向课题经费。')
        }
        if(channel==='横向科研'){
          if(builtin){
            doc('项目负责人审批')
            tip(28,'预算内按横向接待简化手续核对，接待费不得超过直接费用预算的 40%。')
          }
          if(schoolRules.businessReceptionApprovalFen>0&&cost>=schoolRules.businessReceptionApprovalFen)
            request(28,'横向业务接待大额支出的二级单位分管领导或授权审批人加签')
          if(builtin&&Number(w.budget)>0&&Number(w.used)>=0&&w.used&&cents(w.used)*5>cents(w.budget)*2)
            warn(28,'横向课题累计业务接待费超过直接费用预算的 40%。')
        }
      }
      if(builtin&&meal!=='工作简餐'){
        if(w.guests>0&&w.companions!==undefined&&w.companions!==''){
          const max=w.guests<=10?3:Math.floor(w.guests/3)
          if(Number(w.companions)>max)warn(mealPage,'接待 '+w.guests+' 人，陪同人数不得超过 '+max+' 人。')
        }else tip(mealPage,'接待对象不超过 10 人时陪同最多 3 人，超过 10 人时最多三分之一。')
      }
    }
    if(builtin&&meal==='外宾接待'){
      doc('国（境）外来宾接待预算审批单及审批手续')
      tip('29–30','按来宾级别及宴请类型核对标准和陪同人数，专项经费、先审批、一次报销。')
      if(!limit)tip(29,'请选宴请规格，日常伙食请按本校外宾接待标准核对。')
      if(ref&&validDate(b.issueDate)&&ref.slice(0,4)>b.issueDate.slice(0,4)&&b.issueDate.slice(5,7)<'11')
        warn(30,'外宾接待不得跨年度报销，11、12 月票据除外。')
    }
    if(limit>0){
      if(!(w.diners>0&&meals>0))tip(mealPage,'请核对一次用餐总人数和金额，每人每次限 '+yuan(limit)+' 元。')
      else if(meals>limit*w.diners)warn(mealPage,meal+'合计 '+yuan(meals)+' 元，'+w.diners+' 人上限 '+yuan(limit*w.diners)+' 元（每人 '+yuan(limit)+' 元）。')
      else tip(mealPage,meal+'按 '+w.diners+' 人核算，单次总额上限 '+yuan(limit*w.diners)+' 元。')
    }
  }

  // Layer 1 + 2: Meeting & training configurable daily quota (exact integer fen arithmetic).
  for(const k of ['会议','培训'])if(has(k)){
    const training=k==='培训', page=training?'35–37':'32–34'
    if(builtin){
      doc(k+'通知','实际参加人员签到表原件','费用明细及支付记录',k+'审批表及报销汇总表或预约报销单')
      tip(page,'校内举办的'+k+'须事前审批'+(evMonths>0?'，结束后 '+evMonths+' 个月内一次结清':'')+'。涉及酬金另办酬金预约，购货或服务核对采购审批表或合同。')
      if(sci)tip(page,'科研经费由项目负责人审核后报二级单位主要负责人审批，核实预算及报销手续。')
      if(!training)tip(33,'会议原则上提前审批。会议费不得向校内工作人员发放劳务费，酬金单独列支。')
      else tip('35–37','培训须提前审批，讲课费按实际学时核对。')
      if(w.participants>0&&w.staff&&Number(w.staff)>(training?Math.min(10,w.participants/10):w.participants/10))
        warn(page,training?'培训工作人员超过参训人员的 10% 或超过 10 人。':'会议工作人员超过代表的 10%，竞赛等获批例外上限为 15%。')
    }
    const dayFen=schoolRules.meetingDayFen||0
    const lodgeDed=schoolRules.meetingLodgingDeductionFen||0
    const mealDed=schoolRules.meetingMealDeductionFen||0
    if(dayFen>0){
      const base=Math.max(0,dayFen-(w.lodging==='否'?lodgeDed:0)-(w.catering==='否'?mealDed:0))
      if(w.participants>0&&w.days>0&&w.lodging&&w.catering){
        const n=Number(w.days), weight10=training&&n>30?300+(n-30)*7:n*10
        const limit=Math.round(base*weight10*w.participants/10)
        const mealLimit=Math.round((w.catering==='否'?0:mealDed)*weight10*w.participants/10)
        if(cents(w.quota||'0')>limit)warn(page,k+'定额内支出超过 '+yuan(limit)+' 元，请核对人数、天数和定额外费用。')
        if(mealDed>0&&cents(w.food||'0')>mealLimit)warn(page,k+'伙食支出超过定额 '+yuan(mealLimit)+' 元，不能调剂。')
        tip(page,'定额部分按参加人数与天数估算为 '+yuan(limit)+' 元，伙食上限 '+yuan(mealLimit)+' 元。')
      }else if(builtin){
        tip(page,'综合标准每人每天 '+yuan(dayFen)+' 元，未安排住宿扣 '+yuan(lodgeDed)+' 元，未安排就餐扣 '+yuan(mealDed)+' 元。'+(training?'超过 30 天的部分按 70% 计算。':''))
      }
    }
  }
  result.docs=[...docs]
  result.missing=result.docs.filter(key=>!w.docs?.[key])
  return result
}
const guestLimits={'宴请（有省领导）':40000,'宴请（有校领导或院士）':30000,'宴请（其他）':25000,'自助餐':15000,'冷餐':15000,'酒会':10000,'茶会':6000}
