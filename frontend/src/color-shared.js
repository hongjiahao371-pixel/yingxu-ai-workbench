// Common skin qualification, spatial masks and 2048 point curves for both monitors.
export const gradeFunctions=String.raw`uniform vec2 dims;
uniform int countLocal,countSkin,mode,subjectIndex;
uniform float primarySat,protection,wipe;
uniform vec4 geometry[24]; // normalized center and radii
uniform vec4 blurShape[24]; // cos, sin, feather, matte source
uniform vec4 local[12]; // opacity, invert, sat, mask texture index or -1
const vec3 Y=vec3(.2126,.7152,.0722);
float ramp(float x,float lo,float hi){return clamp((x-lo)/(hi-lo),0.,1.);}
float qualifier(vec2 p){
 vec3 s=sourceAt(p);
 float hi=max(s.r,max(s.g,s.b)),lo=min(s.r,min(s.g,s.b)),d=hi-lo;
 if(d<.0001||hi<.077)return 0.;
 float hue=hi==s.r?(s.g-s.b)/d:(hi==s.g?2.+(s.b-s.r)/d:4.+(s.r-s.g)/d);
 float h=mod(hue*30.+180.,180.),v=hi*255.,sat=d/hi*255.;
 return (1.-ramp(h,17.,30.)+ramp(h,168.,177.))*ramp(sat,10.,40.)*(1.-ramp(sat,145.,215.))*ramp(v,20.,68.);
}
float shape(int idx){
 vec4 dim=geometry[idx],f=blurShape[idx];
 vec2 d=(uv-dim.xy)*dims;
 vec2 z=abs(vec2(dot(d,f.xy),dot(d,vec2(-f.y,f.x)))/(dim.zw*dims));
 float r=f.w>.5?max(z.x,z.y):length(z);
 return f.z>0.?smoothstep(0.,f.z,1.-r):step(r,1.);
}
float skin(){
 float k=countSkin==0?1.:0.;
 for(int j=0;j<LAYERS;j++){if(j>=countSkin)break;k=max(k,shape(LAYERS+j));}
 if(k<=0.)return 0.;
 // Nine taps approximate the reference 5x5 Gaussian, with radius scaled
 // to the same 1280-pixel qualification plane as in the CPU implementation.
 vec2 stepPx=vec2(max(1.,floor(max(dims.x,dims.y)/1280.+.5)))/dims;
 vec2 x=stepPx*vec2(1.28,0.),y=stepPx*vec2(0.,1.28);
 float a=.147*qualifier(uv);
 a+=.118*(qualifier(uv-x)+qualifier(uv+x)+qualifier(uv-y)+qualifier(uv+y));
 a+=.09525*(qualifier(uv-x-y)+qualifier(uv+x-y)+qualifier(uv+x+y)+qualifier(uv-x+y));
 return k*a;
}
float rawAlpha(int i){
 int j=int(local[i].w);
 return j<0?shape(i):j==0?texture(alpha0,uv).r:j==1?texture(alpha1,uv).r:texture(alpha2,uv).r;
}
float maskAlpha(int i){
 float m=rawAlpha(i);
 return mix(m,1.-m,local[i].y);
}
vec3 grade(vec3 c,int row,float s) {
 vec3 x=(c*(LUT-1.)+.5)/LUT;
 float y=(float(row)+.5)/ROWS;
 vec3 graded=vec3(texture(curves,vec2(x.r,y)).r,texture(curves,vec2(x.g,y)).g,texture(curves,vec2(x.b,y)).b);
 return clamp(graded+s*(graded-dot(graded,Y)),0.,1.);
}
`
