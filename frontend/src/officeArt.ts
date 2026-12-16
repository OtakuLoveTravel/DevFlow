// 取自 v1.3 virtual-team.html。只生成固定图形，所有业务文字由 Vue 转义渲染。
export const seats=[[171,164],[540,164],[365,410],[909,164],[715,410]]
const outfits=['#d46248','#4379cb','#8761bc','#188e86','#404c70']
const hair=['#663c36','#282d41','#4b3040','#673e28','#323c4c']
function relaxing(){
 const fish=P('M-7 0L-15 -6V6Z','#ef8d42')+E(1,0,10,7,'#f7a141')+E(6,-1,1.8,1.8,'#663d31')+E(0,2,3,2,'#f8d18a')
 return '<g class="rest">'+G(51,-69,E(-17,15,3,3,'#fffdf1')+E(-12,10,4,4,'#fffdf1')+R(-19,-15,40,28,'#fffdf1',13)+fish)+'</g>'+
 '<g class="phone">'+R(-16,-34,22,33,'#253b55',5)+R(-13,-31,16,25,'#93d6e5',3)+R(-11,-27,11,6,'white',2)+R(-9,-18,10,5,'#349a85',2)+E(-16,-11,6,7,'#ffd1a5')+E(6,-11,6,7,'#ffd1a5')+'</g>'
}

const R=(x:number,y:number,w:number,h:number,c:string,r=0)=>`<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}" fill="${c}"/>`
const E=(x:number,y:number,a:number,b:number,c:string)=>`<ellipse cx="${x}" cy="${y}" rx="${a}" ry="${b}" fill="${c}"/>`
const G=(x:number,y:number,inside:string,attr='')=>`<g transform="translate(${x} ${y})" ${attr}>${inside}</g>`
const T=(x:number,y:number,v:string,size=14,c='#344257')=>`<text x="${x}" y="${y}" fill="${c}" font-size="${size}" font-weight="650" text-anchor="middle">${v}</text>`
const P=(d:string,c:string)=>`<path d="${d}" fill="${c}"/>`
const rep=(n:number,f:(i:number)=>string)=>Array.from({length:n},(_,i)=>f(i)).join('')
function plant(x:number,y:number,k=1){
 return G(x,y,`<g transform="scale(${k})">`+E(0,1,24,7,'#71422429')+R(-15,-27,30,29,'#be6645',6)+R(-17,-28,34,8,'#ed9966',3)+
 rep(7,j=>`<ellipse cx="0" cy="-46" rx="9" ry="23" fill="${['#267061','#58a575','#388965','#86bc71'][j%4]}" transform="rotate(${j*26-78} 0 -27)"/>`)+'</g>')
}
export const windowPane=R(0,0,192,69,'#93b6b7',4)+R(4,3,184,62,'#aee1ed')+R(14,18,35,6,'#fff',3)+R(121,9,24,5,'#fff',3)+
 rep(12,i=>R(4+i*15,58-i%4*6,14,7+i%4*6,i%2?'#83bed1':'#91cbd7')+R(7+i*15,60-i%4*6,3,4,'#d9eeef'))+
 R(3,39,186,4,'#fff8e7')+R(93,0,6,66,'#fff8e7')+R(-4,65,200,6,'#fdf6de',2)+R(-4,71,200,3,'#ba9774')
export const officeSofa=R(0,6,161,104,'#94685033',22)+R(0,0,158,100,'#508689',16)+R(5,0,148,38,'#83b4a6',14)+R(12,37,66,52,'#71a99e',10)+R(80,37,66,52,'#71a99e',10)+R(0,27,18,63,'#8cc2b0',8)+R(140,27,18,63,'#8cc2b0',8)+R(21,17,34,35,'#f7c271',7)+R(100,20,32,32,'#fff3d0',7)
export const printerCabinet=R(0,8,143,97,'#9f7350',6)+R(0,0,143,74,'#fff1cd',7)+R(10,11,55,51,'#526575',5)+R(16,16,43,14,'#314455',3)+R(29,33,17,6,'#434452')+R(25,39,26,17,'#e3b25b',4)+R(17,74,51,28,'#bc885a',3)+R(75,74,51,28,'#bc885a',3)+plant(105,59,.78)
export const shelf=R(0,0,114,69,'#926348',3)+R(4,3,106,61,'#694837')+rep(2,j=>rep(11,i=>R(7+i*9,10+j*31+i%3*3,8,17-i%3*3,['#f6ce8e','#74a292','#d47967','#b1c4c7','#eae3d1'][((j+i)*3)%5],1)+R(9+i*9,22+j*31,4,2,'#fff4c8'))+R(0,27+j*31,114,5,'#db9e66'))
function room(){
 return R(0,0,1080,542,'#eee0c7')+rep(17,j=>R(0,89+j*28,1080,27,['#eed6b4','#f4ddbe','#f3daba'][j%3])+rep(8,i=>R(i*161-(j%3)*55,89+j*28,1,27,'#dec39f')+R(i*161-(j%3)*55+28,94+j*28,60,2,'#efd4af',1)))+
 R(0,0,1080,86,'#d4e2d7')+R(0,78,1080,6,'#fff8e6')+R(0,84,1080,6,'#ae8161')+
 G(70,0,windowPane)+G(818,0,windowPane)+G(304,9,shelf)+G(662,9,shelf)+
 R(455,14,170,49,'#b3c4b9',6)+R(455,10,170,49,'#214c50',6)+T(540,42,'DevFlow',23,'#fff6d5')+
 plant(35,117,.9)+plant(1046,117,.9)+plant(204,486,.8)+plant(876,486,.8)+
 G(30,345,officeSofa)+
 G(900,345,printerCabinet)+
 R(0,534,1080,8,'#be926e')
}
function person(i:number,standing=false){
 const color=outfits[i],h=hair[i],skin='#ffd1a5'
 const body=R(-19,-43,38,37,color,10)+P('M-9 -40L0 -28L9 -40Z','#ffedd4')+R(-3,-30,6,11,'#ffffff55',2)
 const head=(i===0||i===2?R(-26,-76,52,53,h,15):'')+(i===0?E(13,-80,14,12,h):'')+
 R(-24,-81,48,44,h,16)+E(-22,-53,5,6,skin)+E(22,-53,5,6,skin)+R(-20,-71,40,36,skin,12)+
 [P('M-22 -72Q-5 -94 22 -70L22 -54L6 -67Q-5 -56 -22 -58Z',h),P('M-22 -69L-18 -84L-10 -79L2 -89L20 -79L24 -61L11 -66L0 -60L-2 -66L-21 -59Z',h),R(-22,-75,44,15,h,6)+R(-13,-63,6,8,h,3)+R(12,-69,10,22,h,5),P('M-21 -65Q-10 -91 18 -72L22 -60L1 -64L-14 -56Z',h),P('M-23 -69L2 -83L20 -74L22 -60L9 -68L-22 -59Z',h)][i]+
 E(-14,-46,4,2,'#ef9e86')+E(14,-46,4,2,'#ef9e86')+
 '<g class="eyes">'+E(-9,-52,2.2,3.3,'#322a35')+E(9,-52,2.2,3.3,'#322a35')+'</g>'+
 '<path d="M-3 -44Q0 -41 3 -44" fill="none" stroke="#a4594d" stroke-width="1.7" stroke-linecap="round"/>'+
 (i===4||i===1?'<g fill="none" stroke="#364351" stroke-width="2"><rect x="-18" y="-58" width="16" height="12" rx="4"/><rect x="2" y="-58" width="16" height="12" rx="4"/><path d="M-2 -53h4"/></g>':'')+
 (i===3?'<path d="M-26 -56v-9a26 24 0 0 1 52 0v9" fill="none" stroke="#264052" stroke-width="4"/>'+R(-30,-60,8,17,'#445574',4)+R(22,-60,8,17,'#445574',4):'')
 const legs=standing?[-1,1].map((v,j)=>`<g class="foot${j}">`+R(v*9-6,-17,12,16,'#35405a',3)+R(v*9-7,-4,15,7,'#253048',3)+'</g>').join(''):''
 return legs+body+[-1,1].map((v,j)=>`<g class="arm a${j}">`+R(v*21-6,-33,12,18,color,5)+E(v*21,-14,6,6,skin)+'</g>').join('')+head
}
function furniture(i:number,on:boolean){
 const chair=E(0,34,87,22,'#77462122')+R(-34,-53,68,65,'#3e5463',12)+R(-30,-50,60,51,'#637986',10)+R(-33,-26,66,4,'#435867')
 const table=R(-79,14,13,36,'#966341',2)+R(66,14,13,36,'#966341',2)+R(-84,-6,168,41,'#a96f44',6)+R(-84,-10,168,37,'#f3bb7b',5)+R(-80,23,160,4,'#ffdb95')+
 R(-38,-7,52,13,'#e3e6df',2)+rep(6,j=>R(-35+8*j,-4,6,3,'#839694')+R(-35+8*j,0,6,3,'#839694'))+
 R(25,6,44,10,'#405662',4)+R(40,-15,13,26,'#526977')+R(12,-32,66,39,'#324755',5)+R(15,-29,60,31,'#536977',3)+R(38,-19,12,8,'#8ba4ad',3)+R(67,-2,5,3,on?'#67ffc6':'#adb8bc')+
 E(-61,11,11,4,'#87583333')+R(-70,-6,17,17,outfits[i],3)+E(-62,-6,9,3,'#f5ead7')+E(-62,-6,7,2,'#643e2f')+
 R(-84,35,168,21,'#93613f',3)

 return {chair,table}
}
export const roomArt=room()
export const restArt=relaxing()
export const seatArt=seats.map((_,i)=>({
 ...furniture(i,false),lit:furniture(i,true).table,
 sitting:person(i),standing:person(i,true)
}))
