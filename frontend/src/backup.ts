export function backupSize(value:unknown){
 if(typeof value!=='number'||!Number.isFinite(value)||value<0)return '—'
 const units=['B','KiB','MiB','GiB','TiB']
 const index=Math.min(units.length-1,Math.floor(Math.log(Math.max(1,value))/Math.log(1024)))
 return (value/1024**index).toFixed(index?1:0)+' '+units[index]
}
