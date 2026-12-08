(function () {
  'use strict';
  const panel=document.getElementById('ngo-pilot');
  if (!panel) return;
  const base=panel.dataset.apiBasis;
  if (!/^https:\/\/[a-z0-9.-]+(?::[0-9]{1,5})?$/.test(base)) return;
  const form=panel.querySelector('form'), field=form.querySelector('input');
  const status=panel.querySelector('[role="status"]');
  const send=panel.querySelector('[data-send]'), verify=form.querySelector('button'), logout=panel.querySelector('[data-logout]');
  const match=/^#einladung=([\w-]{43})$/.exec(location.hash);
  let token=match && match[1];
  if (token) history.replaceState(null,'',location.pathname+location.search);
  async function call(action,data){
    return fetch(base+'/private/v3/pilot/'+action,{
      method:data?'POST':'GET', credentials:'include',cache:'no-store',
      referrerPolicy:'no-referrer',
      headers:data?{'Content-Type':'application/json'}:{Accept:'application/json'},
      body:data?JSON.stringify(data):undefined
    });
  }
  send.hidden=!token;
  panel.hidden=false;
  call('session').then(async r=>{
    if (!r.ok) { panel.hidden=true; return; }
    const info=await r.json();
    if (info.manual) {
      send.hidden=true;
      if (token) {
        field.pattern='[0-9]{8}'; field.maxLength=8; form.hidden=false;
        status.textContent='Gib den achtstelligen Code ein, den du separat erhalten hast.'; field.focus();
      }
    }
    if (info.authenticated) {
      logout.hidden=false;
      if (!token) status.textContent='Du bist für die Detailansichten angemeldet.';
    } else if (!token) status.textContent='Für Detailansichten brauchst du einen persönlichen Einladungslink.';
  }).catch(()=>{ if (!token) status.textContent='Der Anmeldestatus ist gerade nicht abrufbar.'; });
  send.addEventListener('click',async()=>{
    send.disabled=true;
    try{
      const r=await call('start',{invite:token});
      if(r.status===429){status.textContent='Bitte warte, bevor du erneut einen Code anforderst.';return;}
      if(!r.ok) throw new Error();
      status.textContent='Wenn deine Einladung noch gültig ist, erhältst du jetzt einen Code per E-Mail.';
      form.hidden=false; field.focus();
    }catch{status.textContent='Der Code konnte momentan nicht angefordert werden.';}
    finally{send.disabled=false;}
  });
  form.addEventListener('submit',async e=>{
    e.preventDefault();verify.disabled=true;
    try{
      const r=await call('verify',{invite:token,code:field.value.trim()});
      if(r.status===401){status.textContent='Der Code oder die Einladung ist ungültig oder abgelaufen.';return;}
      if(r.status===429){status.textContent='Zu viele Versuche. Bitte warte und versuche es später nochmals.';return;}
      if(!r.ok) throw new Error();
      token=null; field.value=''; form.hidden=true; send.hidden=true;
      const session=await call('session');
      if (!session.ok || !(await session.json()).authenticated){
        status.textContent='Der Browser speichert die Anmeldesitzung nicht. Melde dich bitte beim Betreiber.';
        return;
      }
      logout.hidden=false;
      status.textContent='Du bist angemeldet. Suche jetzt nach einer Organisation oder Person.';
      document.getElementById('c2Suche')?.focus();
    }catch{status.textContent='Anmeldung momentan nicht verfügbar.';}
    finally{verify.disabled=false;}
  });
  logout.addEventListener('click',async()=>{
    try{
      const r=await call('logout',{});
      if(!r.ok) throw new Error();
      logout.hidden=true;status.textContent='Du bist abgemeldet.';
    }catch{status.textContent='Abmeldung momentan nicht verfügbar.';}
  });
})();
