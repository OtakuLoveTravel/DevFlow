import {it,expect} from 'vitest'
import {walkFrame,walkRoute} from '../src/officeWalk'
const a={seat:{x:120,y:190},aisle:{x:220,y:350},door:{x:160,y:366},room:1,hall:408}
const b={seat:{x:530,y:855},aisle:{x:435,y:726},door:{x:488,y:698},room:2,hall:622}
it('跨走廊由两扇门和纵向过道连接，递交后空手原路返回',()=>{
 const path=walkRoute(a,b,60)
 expect(path.slice(4,-4)).toEqual([a.door,{x:160,y:408},{x:30,y:408},{x:30,y:622},{x:488,y:622},b.door])
 expect(walkFrame(path,0,2000)).toMatchObject({...a.seat,hand:0})
 expect(walkFrame(path,2300,2000)).toMatchObject({...b.seat,walking:false})
 expect(walkFrame(path,3200,2000)).toMatchObject({returning:true,hand:1})
 expect(walkFrame(path,4850,2000)).toMatchObject({...a.seat,done:true})
})
it('同排递送不出门',()=>{
 const path=walkRoute(a,{...a,seat:{x:340,y:190}},0)
 expect(path.map(p=>p.y)).toEqual([190,350,350,190])
})

it('同室跨排不进入沙发和打印柜占用的边缘',()=>{
 const path=walkRoute(a,{...a,seat:{x:340,y:150},aisle:{x:430,y:100}},0)
 expect(Math.max(...path.map(p=>p.y))).toBeLessThan(a.door.y-10)
})
