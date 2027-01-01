"""Shared pause overlay and per-game keyboard bindings for the Filed arcade."""

ARCADE_CONTROLS = {
    "blocks": [
        {"id": "left", "label": "Move left", "code": "ArrowLeft", "key": "ArrowLeft", "keyCode": 37},
        {"id": "right", "label": "Move right", "code": "ArrowRight", "key": "ArrowRight", "keyCode": 39},
        {"id": "down", "label": "Soft drop", "code": "ArrowDown", "key": "ArrowDown", "keyCode": 40},
        {"id": "rotate", "label": "Rotate piece", "code": "ArrowUp", "key": "ArrowUp", "keyCode": 38},
        {"id": "start", "label": "Start game", "code": "Space", "key": " ", "keyCode": 32},
    ],
    "minesweeper": [],
    "dino": [
        {"id": "jump", "label": "Jump", "code": "ArrowUp", "aliases": ["Space"], "key": "ArrowUp", "keyCode": 38},
        {"id": "duck", "label": "Duck", "code": "ArrowDown", "key": "ArrowDown", "keyCode": 40},
        {"id": "restart", "label": "Restart after a crash", "code": "Enter", "key": "Enter", "keyCode": 13},
    ],
    "invaders": [
        {"id": "left", "label": "Move left", "code": "ArrowLeft", "aliases": ["KeyA"], "key": "ArrowLeft", "keyCode": 37},
        {"id": "right", "label": "Move right", "code": "ArrowRight", "aliases": ["KeyD"], "key": "ArrowRight", "keyCode": 39},
        {"id": "pause-game", "label": "Built-in game pause", "code": "KeyP", "aliases": ["Space"], "key": "p", "keyCode": 80},
        {"id": "start", "label": "Start / confirm", "code": "Enter", "aliases": ["KeyE"], "key": "Enter", "keyCode": 13},
        {"id": "mute", "label": "Mute audio", "code": "KeyM", "key": "m", "keyCode": 77},
        {"id": "fullscreen", "label": "Game fullscreen", "code": "KeyF", "key": "f", "keyCode": 70},
    ],
    "sudoku": [
        {"id": "up", "label": "Move selection up", "code": "ArrowUp", "aliases": ["KeyW"], "key": "ArrowUp", "keyCode": 38},
        {"id": "down", "label": "Move selection down", "code": "ArrowDown", "aliases": ["KeyS"], "key": "ArrowDown", "keyCode": 40},
        {"id": "left", "label": "Move selection left", "code": "ArrowLeft", "aliases": ["KeyA"], "key": "ArrowLeft", "keyCode": 37},
        {"id": "right", "label": "Move selection right", "code": "ArrowRight", "aliases": ["KeyD"], "key": "ArrowRight", "keyCode": 39},
        {"id": "notes", "label": "Toggle notes mode", "code": "KeyN", "key": "n", "keyCode": 78},
        {"id": "hint", "label": "Hint", "code": "KeyH", "key": "h", "keyCode": 72},
        {"id": "undo", "label": "Undo", "code": "KeyU", "key": "u", "keyCode": 85},
        {"id": "erase", "label": "Erase cell", "code": "Backspace", "key": "Backspace", "keyCode": 8},
    ],
    "paddles": [
        {"id": "left-up", "label": "Left paddle up", "code": "KeyQ", "key": "q", "keyCode": 81},
        {"id": "left-down", "label": "Left paddle down", "code": "KeyA", "key": "a", "keyCode": 65},
        {"id": "right-up", "label": "Right paddle up", "code": "KeyP", "key": "p", "keyCode": 80},
        {"id": "right-down", "label": "Right paddle down", "code": "KeyL", "key": "l", "keyCode": 76},
        {"id": "demo", "label": "Start demo", "code": "Digit0", "key": "0", "keyCode": 48},
        {"id": "one-player", "label": "One-player mode", "code": "Digit1", "key": "1", "keyCode": 49},
        {"id": "two-player", "label": "Two-player mode", "code": "Digit2", "key": "2", "keyCode": 50},
    ],
    "terminalformer2": [
        {"id": "left", "label": "Move left", "code": "ArrowLeft", "aliases": ["KeyA", "KeyH"], "key": "ArrowLeft", "keyCode": 37},
        {"id": "right", "label": "Move right", "code": "ArrowRight", "aliases": ["KeyD"], "key": "ArrowRight", "keyCode": 39},
        {"id": "jump", "label": "Jump", "code": "Space", "aliases": ["ArrowUp", "KeyW", "KeyZ"], "key": " ", "keyCode": 32},
        {"id": "down", "label": "Descend", "code": "ArrowDown", "aliases": ["KeyS"], "key": "ArrowDown", "keyCode": 40},
        {"id": "reset", "label": "Respawn at checkpoint", "code": "KeyR", "key": "r", "keyCode": 82},
        {"id": "menu", "label": "In-game menu", "code": "KeyM", "aliases": ["KeyQ"], "key": "m", "keyCode": 77},
        {"id": "confirm", "label": "Confirm / continue", "code": "Enter", "aliases": ["NumpadEnter"], "key": "Enter", "keyCode": 13},
    ],
    "snake": [
        {"id": "left", "label": "Move left", "code": "ArrowLeft", "aliases": ["KeyA"], "key": "ArrowLeft", "keyCode": 37},
        {"id": "right", "label": "Move right", "code": "ArrowRight", "aliases": ["KeyD"], "key": "ArrowRight", "keyCode": 39},
        {"id": "up", "label": "Move up", "code": "ArrowUp", "aliases": ["KeyW"], "key": "ArrowUp", "keyCode": 38},
        {"id": "down", "label": "Move down", "code": "ArrowDown", "aliases": ["KeyS"], "key": "ArrowDown", "keyCode": 40},
        {"id": "pause-game", "label": "Built-in snake pause", "code": "Space", "key": " ", "keyCode": 32},
        {"id": "start", "label": "Start / play again", "code": "Enter", "key": "Enter", "keyCode": 13},
    ],
    "road-hopper": [
        {"id": "forward", "label": "Move forward", "code": "ArrowUp", "key": "ArrowUp", "keyCode": 38},
        {"id": "backward", "label": "Move backward", "code": "ArrowDown", "key": "ArrowDown", "keyCode": 40},
        {"id": "left", "label": "Move left", "code": "ArrowLeft", "key": "ArrowLeft", "keyCode": 37},
        {"id": "right", "label": "Move right", "code": "ArrowRight", "key": "ArrowRight", "keyCode": 39},
    ],
    "drawing-for-nerds": [],
    "draw-guess": [],
    "chess": [
        {"id": "previous-move", "label": "Review previous move", "code": "ArrowLeft", "key": "ArrowLeft", "keyCode": 37},
        {"id": "next-move", "label": "Review next move", "code": "ArrowRight", "key": "ArrowRight", "keyCode": 39},
        {"id": "first-move", "label": "Review from start", "code": "Home", "key": "Home", "keyCode": 36},
        {"id": "latest-move", "label": "Review latest position", "code": "End", "key": "End", "keyCode": 35},
    ],
    "hextris": [
        {"id": "left", "label": "Rotate left", "code": "ArrowLeft", "aliases": ["KeyA"], "key": "ArrowLeft", "keyCode": 37},
        {"id": "right", "label": "Rotate right", "code": "ArrowRight", "aliases": ["KeyD"], "key": "ArrowRight", "keyCode": 39},
        {"id": "speed", "label": "Speed up block", "code": "ArrowDown", "aliases": ["KeyS"], "key": "ArrowDown", "keyCode": 40},
        {"id": "pause-game", "label": "Built-in game pause", "code": "KeyP", "aliases": ["Space"], "key": "p", "keyCode": 80},
        {"id": "confirm", "label": "Start / continue", "code": "Enter", "key": "Enter", "keyCode": 13},
    ],
    "breakout": [
        {"id": "left", "label": "Move paddle left", "code": "ArrowLeft", "aliases": ["KeyA"], "key": "ArrowLeft", "keyCode": 37},
        {"id": "right", "label": "Move paddle right", "code": "ArrowRight", "aliases": ["KeyD"], "key": "ArrowRight", "keyCode": 39},
        {"id": "launch", "label": "Start / launch ball", "code": "Space", "aliases": ["Enter"], "key": " ", "keyCode": 32},
        {"id": "next-level", "label": "Next level (menu)", "code": "ArrowUp", "key": "ArrowUp", "keyCode": 38},
        {"id": "previous-level", "label": "Previous level (menu)", "code": "ArrowDown", "key": "ArrowDown", "keyCode": 40},
    ],
    "2048": [
        {"id": "up", "label": "Move up", "code": "ArrowUp", "aliases": ["KeyW", "KeyK"], "key": "ArrowUp", "keyCode": 38},
        {"id": "right", "label": "Move right", "code": "ArrowRight", "aliases": ["KeyD", "KeyL"], "key": "ArrowRight", "keyCode": 39},
        {"id": "down", "label": "Move down", "code": "ArrowDown", "aliases": ["KeyS", "KeyJ"], "key": "ArrowDown", "keyCode": 40},
        {"id": "left", "label": "Move left", "code": "ArrowLeft", "aliases": ["KeyA", "KeyH"], "key": "ArrowLeft", "keyCode": 37},
        {"id": "restart", "label": "Restart game", "code": "KeyR", "key": "r", "keyCode": 82},
    ],
    "filedle": [
        {"id": "submit", "label": "Submit guess", "code": "Enter", "key": "Enter", "keyCode": 13},
        {"id": "erase", "label": "Erase letter", "code": "Backspace", "key": "Backspace", "keyCode": 8},
    ],
}


# Injected into every game document before its own scripts. It owns the pause scheduler,
# settings overlay, and keyboard event remapping. Settings live in the game's Filed-backed
# localStorage, so they follow the player's account between devices.
PAUSE_SHIM = r"""<script>(function(){
"use strict";
var CFG=__CFG__,STORE_KEY="filed.arcade.controls.v1:"+CFG.id;
var actions=CFG.binds||[],bindings={},pauseCode="Escape",captureId=null;
var paused=false,pauseAt=0,pausedTotal=0;
var nativeDateNow=Date.now.bind(Date),nativePerfNow=window.performance&&window.performance.now?window.performance.now.bind(window.performance):function(){return nativeDateNow();};
var NativeSetTimeout=window.setTimeout.bind(window),NativeClearTimeout=window.clearTimeout.bind(window);
var NativeSetInterval=window.setInterval.bind(window),NativeClearInterval=window.clearInterval.bind(window);
var NativeRAF=window.requestAnimationFrame?window.requestAnimationFrame.bind(window):function(fn){return NativeSetTimeout(function(){fn(nativePerfNow());},16);};
var NativeCancelRAF=window.cancelAnimationFrame?window.cancelAnimationFrame.bind(window):NativeClearTimeout;
var tasks=Object.create(null),nextTaskId=1,rafTasks=Object.create(null),nextRafId=1;
var audioContexts=[],playingMedia=[],runningContexts=[];
function realClock(){return nativePerfNow();}
function virtualClock(){return realClock()-pausedTotal-(paused?realClock()-pauseAt:0);}
try{Date.now=function(){return nativeDateNow()-pausedTotal-(paused?realClock()-pauseAt:0);};}catch(e){}
try{if(window.performance)Object.defineProperty(window.performance,"now",{configurable:true,value:function(){return virtualClock();}});}catch(e){}

/* Freeze game timers while keeping their remaining delays intact. */
function scheduleTask(t){
  if(!t||t.cancelled||paused)return;
  var wait=Math.max(0,t.remaining||0);t.due=virtualClock()+wait;
  t.native=NativeSetTimeout(function(){
    t.native=null;if(t.cancelled||!tasks[t.id])return;
    if(paused){t.remaining=Math.max(0,(t.due||virtualClock())-virtualClock());return;}
    if(!t.interval)delete tasks[t.id];
    else t.remaining=t.delay;
    try{if(typeof t.fn==="function")t.fn.apply(window,t.args);}catch(err){NativeSetTimeout(function(){throw err;},0);}
    if(t.interval&&tasks[t.id]&&!paused&&!t.cancelled){t.remaining=t.delay;scheduleTask(t);}
  },wait);
}
function makeTimer(fn,delay,interval,args){
  var id=nextTaskId++,t={id:id,fn:fn,delay:Math.max(0,Number(delay)||0),remaining:Math.max(0,Number(delay)||0),interval:interval,args:args||[],native:null,cancelled:false};
  tasks[id]=t;if(!paused)scheduleTask(t);return id;
}
function clearTimer(id){var t=tasks[id];if(t){t.cancelled=true;if(t.native!==null)NativeClearTimeout(t.native);delete tasks[id];}else NativeClearTimeout(id);}
window.setTimeout=function(fn,delay){return makeTimer(fn,delay,false,Array.prototype.slice.call(arguments,2));};
window.setInterval=function(fn,delay){return makeTimer(fn,delay,true,Array.prototype.slice.call(arguments,2));};
window.clearTimeout=clearTimer;window.clearInterval=clearTimer;

/* Pause requestAnimationFrame loops without losing their next frame. */
function scheduleFrame(t){if(!t||t.cancelled||paused)return;t.native=NativeRAF(function(ts){t.native=null;if(t.cancelled||!rafTasks[t.id])return;if(paused)return;delete rafTasks[t.id];t.fn(ts-pausedTotal);});}
window.requestAnimationFrame=function(fn){var id=nextRafId++,t={id:id,fn:fn,native:null,cancelled:false};rafTasks[id]=t;if(!paused)scheduleFrame(t);return id;};
window.cancelAnimationFrame=function(id){var t=rafTasks[id];if(t){t.cancelled=true;if(t.native!==null)NativeCancelRAF(t.native);delete rafTasks[id];}else NativeCancelRAF(id);};

/* Track audio created by games and pause only media that was playing beforehand. */
function wrapAudio(name){var Native=window[name];if(!Native||Native.__filedWrapped)return;function Wrapped(){var ctx=Reflect.construct(Native,Array.prototype.slice.call(arguments));audioContexts.push(ctx);return ctx;}Wrapped.prototype=Native.prototype;try{Object.setPrototypeOf(Wrapped,Native);}catch(e){}Wrapped.__filedWrapped=true;try{window[name]=Wrapped;}catch(e){}}
wrapAudio("AudioContext");wrapAudio("webkitAudioContext");
function pauseAudio(){
  playingMedia=[];runningContexts=[];
  Array.prototype.forEach.call(document.querySelectorAll("audio,video"),function(m){if(!m.paused&&!m.ended){playingMedia.push(m);try{m.pause();}catch(e){}}});
  audioContexts.forEach(function(c){if(c&&c.state==="running"){runningContexts.push(c);try{var p=c.suspend();if(p&&p.catch)p.catch(function(){});}catch(e){}}});
}
function resumeAudio(){
  playingMedia.forEach(function(m){try{var p=m.play();if(p&&p.catch)p.catch(function(){});}catch(e){}});playingMedia=[];
  runningContexts.forEach(function(c){try{var p=c.resume();if(p&&p.catch)p.catch(function(){});}catch(e){}});runningContexts=[];
}
function freeze(){
  if(paused)return;var now=virtualClock();paused=true;pauseAt=realClock();
  Object.keys(tasks).forEach(function(k){var t=tasks[k];if(t.native!==null){NativeClearTimeout(t.native);t.native=null;}t.remaining=Math.max(0,(t.due===undefined?now:t.due)-now);});
  Object.keys(rafTasks).forEach(function(k){var t=rafTasks[k];if(t.native!==null){NativeCancelRAF(t.native);t.native=null;}});
  pauseAudio();if(document.body)document.body.classList.add("filed-arcade-paused");
}
function thaw(){
  if(!paused)return;pausedTotal+=realClock()-pauseAt;paused=false;
  Object.keys(tasks).forEach(function(k){scheduleTask(tasks[k]);});
  Object.keys(rafTasks).forEach(function(k){scheduleFrame(rafTasks[k]);});
  resumeAudio();if(document.body)document.body.classList.remove("filed-arcade-paused");
}

function codeForEvent(e){if(e.code)return e.code;var k=e.key||"";if(k.length===1){if(/[a-z]/i.test(k))return "Key"+k.toUpperCase();if(/[0-9]/.test(k))return "Digit"+k;}if(k===" ")return "Space";return k;}
function keyLabel(code){if(code==="Space")return "Space";if(code.indexOf("Arrow")==0)return code.slice(5);if(code.indexOf("Key")==0)return code.slice(3);if(code.indexOf("Digit")==0)return code.slice(5);if(code==="NumpadEnter")return "Num Enter";return code;}
function loadBindings(){
  actions.forEach(function(a){bindings[a.id]=a.code;});
  try{var saved=JSON.parse(window.localStorage.getItem(STORE_KEY)||"null");if(saved&&typeof saved==="object"){
    if(typeof saved.pause==="string"&&saved.pause)pauseCode=saved.pause;
    if(saved.keys&&typeof saved.keys==="object")actions.forEach(function(a){if(typeof saved.keys[a.id]==="string"&&saved.keys[a.id])bindings[a.id]=saved.keys[a.id];});
  }}catch(e){}
}
function saveBindings(){try{window.localStorage.setItem(STORE_KEY,JSON.stringify({pause:pauseCode,keys:bindings}));}catch(e){}}
loadBindings();
function actionForCustom(code){for(var i=0;i<actions.length;i++)if(bindings[actions[i].id]===code)return actions[i];return null;}
function isOldDefault(code){for(var i=0;i<actions.length;i++){var a=actions[i],defaults=[a.code].concat(a.aliases||[]);if(defaults.indexOf(code)>=0&&bindings[a.id]!==a.code)return true;}return false;}
function stopKey(e){if(e.preventDefault)e.preventDefault();if(e.stopImmediatePropagation)e.stopImmediatePropagation();else if(e.stopPropagation)e.stopPropagation();}
function dispatchMapped(e,a){
  var init={key:a.key!==undefined&&a.key!==""?a.key:(a.code==="Space"?" ":a.code),code:a.code,bubbles:true,cancelable:true,composed:true,repeat:!!e.repeat,location:e.location||0,ctrlKey:!!e.ctrlKey,shiftKey:!!e.shiftKey,altKey:!!e.altKey,metaKey:!!e.metaKey};
  var ne;try{ne=new KeyboardEvent(e.type,init);}catch(err){return;}
  try{Object.defineProperty(ne,"keyCode",{get:function(){return a.keyCode||0;}});Object.defineProperty(ne,"which",{get:function(){return a.keyCode||0;}});}catch(err){}
  try{Object.defineProperty(ne,"__filedArcadeSynthetic",{value:true});}catch(err){}
  var target=e.target&&e.target.dispatchEvent?e.target:document;target.dispatchEvent(ne);
}
function isTextTarget(target){return !!(target&&(target.isContentEditable||/^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName||"")));}
function onKeyDown(e){
  if(e.__filedArcadeSynthetic||isTextTarget(e.target))return;
  var code=codeForEvent(e);
  if(captureId){
    if(code){var id=captureId;captureId=null;var used=null;
      used=activeBindingConflict(code,id==="pause"?"pause":id);
      if(used){showCaptureError("That key is already assigned to "+used+".");captureId=id;}
      else if(id==="pause"){pauseCode=code;saveBindings();renderSettings();}
      else{bindings[id]=code;saveBindings();renderSettings();}
    }stopKey(e);return;
  }
  if(!e.repeat&&code===pauseCode){stopKey(e);togglePause();return;}
  if(paused){if(e.stopPropagation)e.stopPropagation();else e.cancelBubble=true;return;}
  var a=actionForCustom(code);
  if(a){if(code!==a.code||code!==bindings[a.id]){stopKey(e);dispatchMapped(e,a);}return;}
  if(isOldDefault(code)){stopKey(e);return;}
}
function onKeyUp(e){
  if(e.__filedArcadeSynthetic||isTextTarget(e.target))return;
  if(captureId){stopKey(e);return;}
  if(paused){if(e.stopPropagation)e.stopPropagation();else e.cancelBubble=true;return;}
  var code=codeForEvent(e),a=actionForCustom(code);
  if(a){if(code!==a.code||code!==bindings[a.id]){stopKey(e);dispatchMapped(e,a);}return;}
  if(isOldDefault(code))stopKey(e);
}
window.addEventListener("keydown",onKeyDown,true);window.addEventListener("keyup",onKeyUp,true);

var uiRoot=null,overlay=null,pausePane=null,settingsPane=null,captureStatus=null;
function activeBindingConflict(code,exceptId){
  if(code===pauseCode&&exceptId!=="pause")return "Pause menu";
  for(var i=0;i<actions.length;i++){
    var a=actions[i];if(a.id===exceptId)continue;
    if(bindings[a.id]===code)return a.label;
    if(bindings[a.id]===a.code&&[a.code].concat(a.aliases||[]).indexOf(code)>=0)return a.label;
  }
  return null;
}
function showCaptureError(message){if(captureStatus)captureStatus.textContent=message;}
function el(tag,cls,txt){var n=document.createElement(tag);if(cls)n.className=cls;if(txt!==undefined)n.textContent=txt;return n;}
function makeButton(text,cls,fn){var b=el("button",cls,text);b.type="button";b.addEventListener("click",fn);return b;}
function setPane(which){pausePane.hidden=which!=="pause";settingsPane.hidden=which!=="settings";}
function togglePause(){if(paused){overlay.hidden=true;thaw();}else{freeze();overlay.hidden=false;setPane("pause");}}
function renderSettings(){
  while(settingsPane.firstChild)settingsPane.removeChild(settingsPane.firstChild);
  settingsPane.appendChild(el("h2","filed-arcade-heading","CONTROLS"));
  settingsPane.appendChild(el("p","filed-arcade-help","Choose a key, then press the key you want to use. Changes save automatically for this game."));
  captureStatus=el("p","filed-arcade-status","");settingsPane.appendChild(captureStatus);
  var pauseRow=el("div","filed-arcade-row");pauseRow.appendChild(el("span","filed-arcade-label","Pause menu"));
  pauseRow.appendChild(makeButton(keyLabel(pauseCode),"filed-arcade-key",function(){captureId="pause";showCaptureError("Press a key for Pause menu. Click Cancel to stop.");}));settingsPane.appendChild(pauseRow);
  actions.forEach(function(a){var row=el("div","filed-arcade-row");row.appendChild(el("span","filed-arcade-label",a.label));row.appendChild(makeButton(keyLabel(bindings[a.id]),"filed-arcade-key",function(){captureId=a.id;showCaptureError("Press a key for "+a.label+". Click Cancel to stop.");}));settingsPane.appendChild(row);});
  if(!actions.length)settingsPane.appendChild(el("p","filed-arcade-help","This game does not expose remappable keyboard gameplay actions. Its board controls are mouse/touch based; you can still customize the pause-menu key above."));
  var footer=el("div","filed-arcade-footer");
  footer.appendChild(makeButton("Cancel key capture","filed-arcade-secondary",function(){captureId=null;showCaptureError("");}));
  footer.appendChild(makeButton("Reset to defaults","filed-arcade-secondary",function(){actions.forEach(function(a){bindings[a.id]=a.code;});pauseCode="Escape";captureId=null;saveBindings();renderSettings();}));
  footer.appendChild(makeButton("Back","filed-arcade-secondary",function(){captureId=null;setPane("pause");}));
  settingsPane.appendChild(footer);
}
function initUI(){
  if(!document.body||document.getElementById("filed-arcade-ui"))return;
  var style=el("style");style.textContent=
    "#filed-arcade-ui{position:fixed;inset:0;z-index:2147483647;pointer-events:none;font-family:var(--links-font,Arial,Helvetica,sans-serif);color:var(--theme-text,var(--filed-ui-text,#dddddd));font-size:14px;line-height:1.45}"+
    "#filed-arcade-ui *{box-sizing:border-box}"+
    "#filed-arcade-ui button{font-family:inherit;appearance:none;-webkit-appearance:none;border:0;border-radius:0;background:none;color:var(--theme-link,var(--links-link,#9bbcff));padding:0;margin:0;min-height:0;font:inherit;text-decoration:underline;cursor:pointer}"+
    "#filed-arcade-ui button:hover{background:none;color:var(--theme-link-hover,var(--links-link-hover,#c5d8ff));text-decoration:none}"+
    "#filed-arcade-ui button:focus-visible{outline:1px dotted var(--theme-accent,var(--theme-link,#9bbcff));outline-offset:3px}"+
    "#filed-arcade-menu{position:absolute;z-index:3;right:9px;top:9px;pointer-events:auto;border:0;border-radius:0;background:none;color:var(--theme-link,var(--links-link,#9bbcff));padding:0;font:inherit;font-size:13px;cursor:pointer;text-decoration:underline}"+
    "#filed-arcade-overlay{position:absolute;z-index:2;inset:0;display:flex;align-items:center;justify-content:center;padding:14px;background:rgba(0,0,0,.58);pointer-events:auto}"+
    "#filed-arcade-overlay[hidden],#filed-arcade-pane-pause[hidden],#filed-arcade-pane-settings[hidden]{display:none!important}"+
    "#filed-arcade-dialog{width:min(520px,100%);max-height:calc(100% - 8px);overflow:auto;background:var(--theme-panel-bg,var(--filed-ui-surface,#181818));color:var(--theme-text,var(--filed-ui-text,#dddddd));border:1px solid var(--theme-border,var(--filed-ui-border,#555555));border-radius:0;box-shadow:none;padding:20px}"+
    "#filed-arcade-title{margin:0 0 4px;color:var(--theme-text,var(--filed-ui-text,#dddddd));font-size:20px;letter-spacing:0;font-weight:600}"+
    "#filed-arcade-subtitle{margin:0 0 18px;color:var(--theme-muted,var(--filed-ui-muted,#888888));font-size:12px}"+
    ".filed-arcade-heading{margin:0 0 8px;font-size:16px;letter-spacing:0;color:var(--theme-text,var(--filed-ui-text,#dddddd));font-weight:600}"+
    ".filed-arcade-help{margin:0 0 14px;color:var(--theme-muted,var(--filed-ui-muted,#888888));font-size:12px}"+
    ".filed-arcade-status{min-height:18px;margin:0 0 10px;color:var(--theme-error,#ff9999);font-size:12px}"+
    ".filed-arcade-actions,.filed-arcade-footer{display:flex;flex-wrap:wrap;gap:8px;margin-top:16px}"+
    ".filed-arcade-primary,.filed-arcade-secondary,.filed-arcade-key{display:inline-block;border:0;border-radius:0;background:none;color:var(--theme-link,var(--links-link,#9bbcff));padding:0;min-height:0;font:inherit;font-size:13px;cursor:pointer;text-decoration:underline}"+
    ".filed-arcade-primary{font-weight:600;min-width:0}"+
    ".filed-arcade-key{min-width:84px;text-align:right;font-family:var(--links-mono,monospace);font-size:12px}"+
    ".filed-arcade-row{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:8px 0;border-bottom:1px solid var(--theme-divider,var(--filed-ui-divider,#292929))}"+
    ".filed-arcade-label{font-size:13px;color:var(--theme-text,var(--filed-ui-text,#dddddd))}"+
    ".filed-arcade-key{min-width:84px;text-align:center;background:none;font-family:var(--links-mono,monospace);font-size:12px}"+
    "body.filed-arcade-paused>:not(#filed-arcade-ui),body.filed-arcade-paused>:not(#filed-arcade-ui) *{animation-play-state:paused!important;transition:none!important}";
  document.head.appendChild(style);
  uiRoot=el("div");uiRoot.id="filed-arcade-ui";
  var menu=makeButton("Menu","",togglePause);menu.id="filed-arcade-menu";uiRoot.appendChild(menu);
  overlay=el("div");overlay.id="filed-arcade-overlay";overlay.hidden=true;
  var dialog=el("div");dialog.id="filed-arcade-dialog";
  pausePane=el("section");pausePane.id="filed-arcade-pane-pause";
  pausePane.appendChild(el("h1","","PAUSED")).id="filed-arcade-title";
  pausePane.appendChild(el("p",""," "+CFG.title)).id="filed-arcade-subtitle";
  if(CFG.pauseNote)pausePane.appendChild(el("p","filed-arcade-help",CFG.pauseNote));
  var actionsBox=el("div","filed-arcade-actions");
  actionsBox.appendChild(makeButton("Resume","filed-arcade-primary",togglePause));
  actionsBox.appendChild(makeButton("Keybinds & settings","filed-arcade-secondary",function(){renderSettings();setPane("settings");}));
  pausePane.appendChild(actionsBox);
  settingsPane=el("section");settingsPane.id="filed-arcade-pane-settings";settingsPane.hidden=true;
  dialog.appendChild(pausePane);dialog.appendChild(settingsPane);overlay.appendChild(dialog);uiRoot.appendChild(overlay);document.body.appendChild(uiRoot);
}
if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",initUI,{once:true});else initUI();
})();</script>"""
