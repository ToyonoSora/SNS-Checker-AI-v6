let latestAnalysis=null, me=null;
const $=id=>document.getElementById(id);
function formatValue(v){
 if(v==null)return "";
 if(typeof v==="string"||typeof v==="number"||typeof v==="boolean")return String(v);
 if(Array.isArray(v))return v.map(formatValue).filter(Boolean).join("、");
 return JSON.stringify(v);
}
async function api(url, options={}){
 const r=await fetch(url,options);
 let data={};
 try{data=await r.json()}catch{}
 if(!r.ok){
  const msg=data.detail?formatValue(data.detail):`HTTP ${r.status}`;
  throw new Error(msg);
 }
 return data;
}
function formData(form){return new FormData(form)}
function colorName(c){return ({blue:"青",green:"緑",yellow:"黄",orange:"オレンジ",red:"赤"})[c]||c}
function decisionName(d){return ({allowed:"許可",warning:"警告",blocked:"ブロック"})[d]||d}
function showMessage(id,msg){$(id).textContent=msg||""}
async function refresh(){
 me=await api("/api/me");
 $("auth").hidden=me.logged_in;$("app").hidden=!me.logged_in;
 if(!me.logged_in)return;
 $("welcome").textContent=me.username+ (me.is_admin?"（管理者）":"");
 $("accountInfo").textContent=`アカウント色：${colorName(me.color)} ／ 警告 ${me.thresholds.warning}点・投稿禁止 ${me.thresholds.blocked}点`;
 $("admin").hidden=!me.is_admin;if(me.is_admin)await loadAdmin();
}
$("loginForm").addEventListener("submit",async e=>{e.preventDefault();try{await api("/api/login",{method:"POST",body:formData(e.target)});e.target.reset();showMessage("authMsg","");await refresh()}catch(x){showMessage("authMsg",x.message)}});
$("registerForm").addEventListener("submit",async e=>{e.preventDefault();try{await api("/api/register",{method:"POST",body:formData(e.target)});showMessage("authMsg","登録しました。ログインしてください。");e.target.reset()}catch(x){showMessage("authMsg",x.message)}});
$("logout").onclick=async()=>{await api("/api/logout",{method:"POST"});latestAnalysis=null;await refresh()};
$("analyze").onclick=async()=>{
 const fd=new FormData();fd.append("text",$("postText").value);if($("postImage").files[0])fd.append("image",$("postImage").files[0]);
 $("analyze").disabled=true;$("analysis").hidden=true;$("publish").disabled=true;showMessage("postMsg","分析中です…");
 try{
  latestAnalysis=await api("/api/analyze",{method:"POST",body:fd});
  const a=latestAnalysis, d=a.decision, box=$("analysis");box.hidden=false;box.className="result "+d;
  const cats=Array.isArray(a.categories)?a.categories.map(formatValue).filter(Boolean).join("、"):formatValue(a.categories);
  const reason=formatValue(a.reason);
  const suggestion=formatValue(a.suggestion);
  box.innerHTML=`<b>判定：${decisionName(d)}</b><p>不適切スコア：<strong>${formatValue(a.score)}/100</strong></p><p>${escapeHtml(reason)}</p><p>カテゴリ：${escapeHtml(cats||"なし")}</p>${suggestion?`<p>修正案：${escapeHtml(suggestion)}</p>`:""}<p class="muted">判定元：${escapeHtml(formatValue(a.provider))}</p>`;
  if(a.api_error)box.innerHTML+=`<details><summary>Gemini APIエラー詳細</summary><pre>${escapeHtml(formatValue(a.api_error))}</pre></details>`;
  if(d==="blocked"){ $("publish").disabled=true;showMessage("postMsg","投稿禁止閾値以上です。投稿内容は保存されません。内容を修正して再分析してください。");}
  else {$("publish").disabled=false;showMessage("postMsg",d==="warning"?"警告判定です。内容を確認して投稿できます。":"投稿できます。");}
 }catch(x){showMessage("postMsg",x.message)}finally{$("analyze").disabled=false}
};
$("publish").onclick=async()=>{
 if(!latestAnalysis||latestAnalysis.decision==="blocked")return;
 const fd=new FormData();
 fd.append("text",$("postText").value);
 fd.append("score",String(Number(latestAnalysis.score ?? 0)));
 if($("postImage").files[0])fd.append("image",$("postImage").files[0]);
 $("publish").disabled=true;
 try{
  const result=await api("/api/posts",{method:"POST",body:fd});
  showMessage("postMsg",result.decision==="warning"?"警告付きで投稿を保存しました。":"投稿しました。");
  $("postText").value="";$("postImage").value="";latestAnalysis=null;$("analysis").hidden=true;await refreshMe();
 }catch(x){
  showMessage("postMsg",x.message);$("publish").disabled=false;
 }
};
async function refreshMe(){me=await api("/api/me");$("accountInfo").textContent=`アカウント色：${colorName(me.color)} ／ 警告 ${me.thresholds.warning}点・投稿禁止 ${me.thresholds.blocked}点`}
async function loadAdmin(){
 const [u,s]=await Promise.all([api("/api/admin/users"),api("/api/admin/settings")]);
 $("users").innerHTML=u.users.map(x=>`<div class="adminrow"><b>${escapeHtml(x.username)}</b><span class="muted">ID ${x.id}${x.is_admin?"・管理者":""}</span><select data-color="${x.id}">${["blue","green","yellow","orange","red"].map(c=>`<option value="${c}" ${x.color===c?"selected":""}>${colorName(c)}</option>`).join("")}</select><button data-save-color="${x.id}">色を保存</button></div>`).join("");
 document.querySelectorAll("[data-save-color]").forEach(b=>b.onclick=async()=>{const id=b.dataset.saveColor,fd=new FormData();fd.append("color",document.querySelector(`[data-color="${id}"]`).value);try{await api(`/api/admin/users/${id}/color`,{method:"POST",body:fd});await refresh()}catch(e){alert(e.message)}});
 $("thresholds").innerHTML=["blue","green","yellow","orange","red"].map(c=>`<form class="adminrow" data-threshold="${c}"><b>${colorName(c)}</b><label>警告 <input name="warning" type="number" min="0" max="100" value="${s.thresholds[c].warning}" style="width:75px"></label><label>ブロック <input name="blocked" type="number" min="0" max="100" value="${s.thresholds[c].blocked}" style="width:75px"></label><button>保存</button></form>`).join("");
 document.querySelectorAll("[data-threshold]").forEach(f=>f.onsubmit=async e=>{e.preventDefault();try{await api("/api/admin/settings/"+f.dataset.threshold,{method:"POST",body:formData(f)});alert("閾値を保存しました。");await refresh()}catch(x){alert(x.message)}});
}
function escapeHtml(s){return String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]))}
refresh().catch(e=>showMessage("authMsg",e.message));