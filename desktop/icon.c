#include <CoreGraphics/CoreGraphics.h>
#include <ImageIO/ImageIO.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
int main(int argc,char **argv){
    int size = atoi(argv[1]);
    CGColorSpaceRef space = CGColorSpaceCreateDeviceRGB();
    CGContextRef c = CGBitmapContextCreate(NULL,size,size,8,size*4,space,kCGImageAlphaPremultipliedLast);
    CGContextScaleCTM(c,size/1024.,size/1024.);
    CGPathRef path=CGPathCreateWithRoundedRect(CGRectMake(72,72,880,880),205,205,NULL);
    CGContextAddPath(c,path);
    CGContextClip(c);
    CGFloat colors[]={0.22,0.19,0.69,1,0.47,0.4,1,1};
    CGGradientRef g=CGGradientCreateWithColorComponents(space,colors,NULL,2);
    CGContextDrawLinearGradient(c,g,CGPointMake(200,72),CGPointMake(780,952),3);
    CGContextSetLineCap(c,kCGLineCapRound);
    CGContextSetLineJoin(c,kCGLineJoinRound);
    CGContextSetLineWidth(c,83);
    CGContextSetRGBStrokeColor(c,1,1,1,1);
    CGContextMoveToPoint(c,324,319);
    CGContextAddLineToPoint(c,713,708);
    CGContextMoveToPoint(c,373,716);
    CGContextAddLineToPoint(c,721,716);
    CGContextAddLineToPoint(c,721,368);
    CGContextStrokePath(c);
    CGContextSetRGBStrokeColor(c,0.79,0.77,1,1);
    CGContextMoveToPoint(c,275,542);
    CGContextAddLineToPoint(c,352,619);
    CGContextMoveToPoint(c,425,270);
    CGContextAddLineToPoint(c,551,396);
    CGContextStrokePath(c);
    CGImageRef im=CGBitmapContextCreateImage(c);
    CFURLRef dest=CFURLCreateFromFileSystemRepresentation(NULL,(const UInt8*)argv[2],strlen(argv[2]),false);
    CGImageDestinationRef sink=CGImageDestinationCreateWithURL(dest,CFSTR("public.png"),1,NULL);
    CGImageDestinationAddImage(sink,im,NULL);
    return !CGImageDestinationFinalize(sink);
}
