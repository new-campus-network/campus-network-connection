import React,{useEffect,useRef} from 'react';
export function NoticeDialog({message,onClose}){
  const dialog=useRef(null);
  useEffect(()=>{if(message&&!dialog.current.open)dialog.current.showModal();if(!message&&dialog.current.open)dialog.current.close();},[message]);
  return <dialog ref={dialog} className="notice-dialog" aria-label="操作提示" onClose={onClose} onCancel={onClose}><p>{message}</p><button autoFocus type="button" onClick={()=>dialog.current.close()}>知道了</button></dialog>;
}
