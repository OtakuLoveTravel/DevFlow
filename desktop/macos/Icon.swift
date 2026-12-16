import AppKit

// 与前端 DevFlowMark 的两个色块共用比例，生成本机应用图标。
let dir = URL(fileURLWithPath:CommandLine.arguments[1])
for points in [16,32,128,256,512] {
    for scale in [1,2] {
        let px = points*scale
        let bitmap = NSBitmapImageRep(bitmapDataPlanes:nil,pixelsWide:px,pixelsHigh:px,bitsPerSample:8,
            samplesPerPixel:4,hasAlpha:true,isPlanar:false,colorSpaceName:.deviceRGB,bytesPerRow:0,bitsPerPixel:0)!
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep:bitmap)
        let ctx=NSGraphicsContext.current!.cgContext
        ctx.scaleBy(x:CGFloat(px)/40.0,y:CGFloat(px)/40.0)
        NSColor(srgbRed:0.07,green:0.4,blue:0.32,alpha:1).setFill()
        NSBezierPath(roundedRect:NSRect(x:2,y:2,width:36,height:36),xRadius:8,yRadius:8).fill()
        ctx.translateBy(x:4,y:4)
        ctx.setFillColor(NSColor.white.cgColor)
        ctx.move(to:CGPoint(x:4,y:27));ctx.addLine(to:CGPoint(x:17,y:27))
        ctx.addArc(center:CGPoint(x:17,y:16),radius:11,startAngle:.pi/2,endAngle: -.pi/2,clockwise:true)
        ctx.addLine(to:CGPoint(x:4,y:5));ctx.addLine(to:CGPoint(x:9,y:11))
        ctx.addArc(center:CGPoint(x:17,y:16),radius:5,startAngle: -.pi/2,endAngle:.pi/2,clockwise:false)
        ctx.addLine(to:CGPoint(x:4,y:21));ctx.closePath();ctx.fillPath()
        ctx.setFillColor(NSColor(srgbRed:0.67,green:0.92,blue:0.78,alpha:1).cgColor)
        ctx.move(to:CGPoint(x:4,y:18));ctx.addLine(to:CGPoint(x:9,y:13.5))
        ctx.addLine(to:CGPoint(x:4,y:7));ctx.closePath();ctx.fillPath()
        NSGraphicsContext.restoreGraphicsState()
        let name="icon_\(points)x\(points)"+(scale==2 ? "@2x" : "")+".png"
        try bitmap.representation(using:.png,properties:[:])!.write(to:dir.appendingPathComponent(name))
    }
}
