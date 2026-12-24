// Read upright, square pixel RGBA frames on stdin. Output geometry only, never images,
// face identity, or recognized text. Units for positions are relative to upright height.
#import <Foundation/Foundation.h>
#import <Vision/Vision.h>
#import <CoreGraphics/CoreGraphics.h>
#include <math.h>
#include <stdio.h>
#include <stdint.h>

static inline int lum(const uint8_t *p) {return (p[0]*54+p[1]*183+p[2]*19)>>8;}
static int W,H;
static double unit;
static uint8_t *pixels;
static inline int at(int x,int y){return lum(pixels+4*(y*W+x));}

// Scan up from the forehead while dark strands remain connected. Conservative
// geometric headroom for pale hair, occlusion and a dark or textured wall.
static double crown(CGRect r) {
    int middle=lrint(CGRectGetMidX(r)), top=lrint(r.origin.y);
    int h=lrint(r.size.height), half=lrint(.37*r.size.width);
    int x0=MAX(0,middle-half),x1=MIN(W,middle+half);
    int start=MIN(H-1,top+lrint(.12*h)), end=MAX(0,top-lrint(.86*h));
    int crown=start, miss=0;
    for (int y=start;y>=end;y--){
        int dark=0;
        for(int x=x0;x<x1;x+=2) if(at(x,y)<99)dark++;
        if(dark>=MAX(2,(x1-x0)*.022)){crown=y;miss=0;}
        else if(++miss>MAX(3,h*.09))break;
    }
    double guess=top-h*.555;
    if(crown<top-h*.12 && crown>end+1)guess=MIN(guess,crown-h*.045);
    if(crown<=end+1)guess=top-h*.59;
    return MAX(0,guess);
}
static double openness(VNFaceLandmarkRegion2D *eye, CGRect b, double *mid) {
    if(!eye.pointCount){*mid=b.origin.y+b.size.height*.38;return 0;}
    CGFloat a=2,z=-1,left=2,right=-1;
    for (int i=0;i<eye.pointCount;i++){
        CGPoint p=eye.normalizedPoints[i];
        a=MIN(a,p.y);z=MAX(z,p.y);left=MIN(left,p.x);right=MAX(right,p.x);
    }
    *mid=b.origin.y+(1-.5*(a+z))*b.size.height;
    return (z-a)*b.size.height/MAX(1,(right-left)*b.size.width);
}
static void face(VNDetectFaceLandmarksRequest *req){
    VNFaceObservation *main=nil;
    double low=0;int count=0;
    for(VNFaceObservation *o in req.results){
        if(o.confidence<.35 || o.boundingBox.size.height<.06)continue;
        count++;
        if(!main || o.boundingBox.size.width>main.boundingBox.size.width)main=o;
        low=MAX(low,(1-o.boundingBox.origin.y)*H);
    }
    printf(",\"people\":%d",count);
    if(count>1)printf(",\"lowest\":%.2f",low*unit);
    if(!main)return;
    CGRect box=main.boundingBox;
    CGRect r=CGRectMake(box.origin.x*W,(1-CGRectGetMaxY(box))*H,box.size.width*W,box.size.height*H);
    VNFaceLandmarkRegion2D *edge=main.landmarks.faceContour;
    if(!edge.pointCount)return;
    double chin=0,chinX=0;
    for(int k=0;k<edge.pointCount;k++){
        CGPoint p=edge.normalizedPoints[k];
        double y=r.origin.y+(1-p.y)*r.size.height;
        if(y>chin){chin=y;chinX=r.origin.x+p.x*r.size.width;}
    }
    double ly,ry;
    double open=(openness(main.landmarks.leftEye,r,&ly)+openness(main.landmarks.rightEye,r,&ry))/2;
    printf(",\"face\":[%.2f,%.2f,%.2f,%.2f,%.2f,%.2f,%.2f,%.3f,%.3f]",
        CGRectGetMidX(r)*unit,(ly+ry)*.5*unit,r.size.width*unit,r.size.height*unit,
        chinX*unit,chin*unit,crown(r)*unit,open,main.landmarks.confidence);
}
static void hands(VNDetectHumanHandPoseRequest *req){
    double x=W,y=H,r=0,b=0;int num=0;
    for(VNHumanHandPoseObservation *hand in req.results){
        NSDictionary *points=[hand recognizedPointsForGroupKey:VNHumanHandPoseObservationJointsGroupNameAll error:nil];
        int good=0;
        for(VNRecognizedPoint *p in points.allValues)if(p.confidence>.45)good++;
        if(good<4)continue;
        for(VNRecognizedPoint *p in points.allValues)if(p.confidence>.30){
            double px=p.location.x*W,py=(1-p.location.y)*H;
            x=MIN(x,px);y=MIN(y,py);r=MAX(r,px);b=MAX(b,py);num++;
        }
    }
    if(num)printf(",\"hand\":[%.1f,%.1f,%.1f,%.1f]",x*unit,y*unit,r*unit,b*unit);
}
static void textRects(VNDetectTextRectanglesRequest *req) {
    int n=0;
    for (VNTextObservation *o in req.results){
        CGRect a=o.boundingBox;
        if(a.size.width<.042 || a.size.height<.010 || a.size.height>.16)continue;
        if(n++==0)printf(",\"text\":[");else printf(",");
        printf("[%.1f,%.1f,%.1f,%.1f]",a.origin.x*W*unit,(1-CGRectGetMaxY(a))*1920,
           CGRectGetMaxX(a)*W*unit,(1-a.origin.y)*1920);
    }
    if(n)printf("]");
}
// Capture high-contrast stroke bands independently of the more expensive
// text boxes. Their temporal edges distinguish an intermittent caption from
// a persistent logo, in particular on the first and last frames of a line.
static void lettering(void){
    int n=0,group=-1,last=0,peak=0,left=W,right=0;
    int gap=MAX(2,round(H/280.)),d=MAX(1,round(H/480.));
    for(int y=H*42/100;y<H;y++){
        int a=W,b=0,num=0,inside=0;
        if(y<H*.954)for(int x=d;x<W-d;x++){
            int v=at(x,y);
            int edge=(v>173 && (v-at(x-d,y)>67 || v-at(x+d,y)>67));
            if(edge&&!inside){num++;a=MIN(a,x);b=MAX(b,x);}
            inside=edge;
        }
        if(num>=7 && b-a>W*.11 && a<W*.58 && b>W*.42){
            if(group<0)group=y;
            left=MIN(left,a);right=MAX(right,b);peak=MAX(peak,num);last=y;
        }else if(group>=0 && y-last>gap){
            if(last-group>=H*.008 && last-group<=H*.14 && peak>=9){
                printf(n++?",":" ,\"strokes\":[");
                printf("[%.1f,%.1f,%.1f,%.1f,%d]",left*unit,group*unit,right*unit,(last+1)*unit,peak);
            }
            group=-1;peak=0;left=W;right=0;
        }
    }
    if(n)printf("]");
}
// Background and central temporal differences on every frame, including between
// words. Do not treat a keyframe in an encoded GOP as an edit.
static void movement(int frame){
    enum { NX=108, NY=160 };
    static uint8_t prior[NY][NX];
    double delta=0,outer=0;int count=0,inner=0,changed=0;
    for(int j=0;j<NY;j++)for(int i=0;i<NX;i++){
        int x=(2*i+1)*W/(2*NX),y=(2*j+1)*H/(2*NY);
        int v=at(x,y),d=abs(v-prior[j][i]);prior[j][i]=v;
        if(i<NX*.13 || i>NX*.87 || j<NY*.075){outer+=d;count++;}
        if(j<NY*.72 && i>NX*.16 && i<NX*.84){
            delta+=d;inner++;if(d>25)changed++;
        }
    }
    printf("\"n\":%d,\"delta\":[%.3f,%.3f,%.4f]",frame,frame?delta/inner:0,frame?outer/count:0,frame?(double)changed/inner:0);
}
int main(int argc,const char **argv) {
    if(argc!=4)return 64;
    W=atoi(argv[1]);H=atoi(argv[2]);int stride=atoi(argv[3]);
    if(W<64||H<64||W>1280||H>1280||stride<1||stride>120)return 65;
    unit=1920./H;
    @autoreleasepool{
        CGColorSpaceRef rgb=CGColorSpaceCreateDeviceRGB();
        VNDetectFaceLandmarksRequest *faces=[VNDetectFaceLandmarksRequest new];
        VNDetectTextRectanglesRequest *text=[VNDetectTextRectanglesRequest new];
        VNDetectHumanHandPoseRequest *hand=[VNDetectHumanHandPoseRequest new];
        hand.maximumHandCount=2;
        for(VNRequest *r in @[faces,text,hand])r.preferBackgroundProcessing=YES;
        size_t len=W*H*4;pixels=malloc(len);if(!pixels)return 66;
        int f=0;
        while(fread(pixels,1,len,stdin)==len)@autoreleasepool{
            CGDataProviderRef pr=CGDataProviderCreateWithData(NULL,pixels,len,NULL);
            CGImageRef im=CGImageCreate(W,H,8,32,W*4,rgb,kCGImageAlphaNoneSkipLast|kCGBitmapByteOrder32Big,pr,NULL,NO,kCGRenderingIntentDefault);
            VNImageRequestHandler *read=[[VNImageRequestHandler alloc] initWithCGImage:im options:@{}];
            NSError *err=nil;
            BOOL detail=f%stride==0;
            if(![read performRequests:detail?@[faces,text,hand]:@[faces] error:&err]){
                fprintf(stderr,"Vision %d %s\n",f,err.localizedDescription.UTF8String);return 67;
            }
            printf("{");movement(f);face(faces);lettering();
            if(detail){hands(hand);textRects(text);}
            printf("}\n");if(++f%60==0)fflush(stdout);
            CGImageRelease(im);CGDataProviderRelease(pr);
        }
        free(pixels);CGColorSpaceRelease(rgb);
        return f>0 && !ferror(stdin)?0:68;
    }
}
