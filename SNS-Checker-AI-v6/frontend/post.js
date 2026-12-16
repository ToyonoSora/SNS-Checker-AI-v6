const $=id=>document.getElementById(id);
function formatValue(v){
 if(v==null)return "";
 if(typeof v==="string"||typeof v==="number"||typeof v==="boolean")return String(v);
 if(Array.isArray(v))return v.map(formatValue).filter(Boolean).join("、");
 return JSON.stringify(v);
}
async function api(url, options={}){
 const r=await fetch(url,{
  ...options,
  cache:"no-store"
 });
 let data={};
 try{data=await r.json()}catch{}
 if(!r.ok){
  const msg=data.detail?formatValue(data.detail):`HTTP ${r.status}`;
  throw new Error(msg);
 }
 return data;
}
function colorName(c){return ({blue:"青",green:"緑",yellow:"黄",orange:"オレンジ",red:"赤"})[c]||c}
function decisionName(d){return ({allowed:"許可",warning:"警告",blocked:"ブロック"})[d]||d}
function showMessage(id,msg){$(id).textContent=msg||""}
function escapeHtml(s){return String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]))}

async function init(){
 const me=await api("/api/me");
 $("needLogin").hidden=me.logged_in;
 $("postApp").hidden=!me.logged_in;
 if(!me.logged_in)return;
 $("welcome").textContent=me.username+(me.is_admin?"（管理者）":"");
 $("accountInfo").textContent=`アカウント色：${colorName(me.color)} ／ 警告 ${me.thresholds.warning}点・投稿禁止 ${me.thresholds.blocked}点`;
 await loadPosts();
}

async function loadPosts(){
 showMessage("postMsg","");
 const data=await api("/api/posts");

 $("posts").innerHTML=data.posts.length
  ? data.posts.map(p=>`
    <article class="post">
      <b>${escapeHtml(p.username)}</b>
      <span class="muted">
        ${decisionName(p.decision)}・
        ${escapeHtml(formatValue(p.score))}点・
        ${escapeHtml(formatValue(p.created_at))}
      </span>

      <p>${escapeHtml(formatValue(p.body))}</p>

      ${p.image_path ? `
        <p>
          <img
            src="/api/posts/${Number(p.id)}/image"
            alt="投稿画像"
            loading="lazy"
            style="max-width:100%;max-height:360px;object-fit:contain;border-radius:8px;"
            onerror="this.alt='画像を読み込めませんでした';this.style.display='none';"
          >
        </p>
      ` : ""}

      <button class="secondary" data-delete="${p.id}">
        削除
      </button>
    </article>
  `).join("")
  : "<p class='muted'>投稿はまだありません。</p>";

 document.querySelectorAll("[data-delete]").forEach(b=>{
  b.onclick=async()=>{
   if(!confirm("この投稿を削除しますか？"))return;
   try{
    await api("/api/posts/"+b.dataset.delete,{method:"DELETE"});
    await loadPosts();
   }catch(e){
    showMessage("postMsg",e.message);
   }
  };
 });
}

$("logout").onclick=async()=>{
 await api("/api/logout",{method:"POST"});
 location.href="/";
};

init().catch(e=>{
 showMessage("postMsg",e.message);
});

// ページを開いたとき・戻ってきたときに投稿一覧を更新
window.addEventListener("pageshow",()=>{
 if(!$("postApp").hidden){
  loadPosts().catch(e=>showMessage("postMsg",e.message));
 }
});

// 別の画面から戻ってきて表示されたときも更新
document.addEventListener("visibilitychange",()=>{
 if(document.visibilityState==="visible" && !$("postApp").hidden){
  loadPosts().catch(e=>showMessage("postMsg",e.message));
 }
});