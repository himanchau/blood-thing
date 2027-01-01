// Optional full-screen output using Dash's rotated KMS surface. Preserve
// the 16:9 aspect ratio with 15 pixels of black above and below the picture.
#define _POSIX_C_SOURCE 200809L
#include "kms.h"
#include "surface.h"
#include <stdint.h>
#include <pthread.h>
#include <signal.h>
#include <stdlib.h>

typedef unsigned U;
#define API(X) \
    X(void,Clear,(U)) \
    X(U,GetError,(void)) \
    X(U,CreateShader,(U)) \
    X(void,CompileShader,(U)) \
    X(void,GetShaderiv,(U,U,int*)) \
    X(void,DeleteShader,(U)) \
    X(U,CreateProgram,(void)) \
    X(void,AttachShader,(U,U)) \
    X(void,BindAttribLocation,(U,U,const char*)) \
    X(void,LinkProgram,(U)) \
    X(void,GetProgramiv,(U,U,int*)) \
    X(void,UseProgram,(U)) \
    X(void,GenTextures,(int,U*)) \
    X(void,BindTexture,(U,U)) \
    X(void,TexParameteri,(U,U,int)) \
    X(void,TexImage2D,(U,int,int,int,int,int,U,U,const void*)) \
    X(void,TexSubImage2D,(U,int,int,int,int,int,U,U,const void*)) \
    X(void,VertexAttribPointer,(U,int,U,unsigned char,int,const void*)) \
    X(void,EnableVertexAttribArray,(U)) \
    X(void,DrawArrays,(U,int,int))
#define DECL(t,n,a) static t(*gl##n)a;
API(DECL)
#define LOAD(t,n,a) gl##n=surface_proc("gl" #n); if(!gl##n)return 0;

enum { TEX=0x0de1, RGB=0x1907, BYTE=0x1401 };
static int setup(unsigned w,unsigned h){
    API(LOAD)
    static const float quad[]={-1,1, 1,1, -1,-1, 1,-1};
    const char *source[]={
        "attribute vec2 pos; varying mediump vec2 uv;"
        "void main(){gl_Position=vec4(pos,0.,1.);uv=vec2(.5)+pos*vec2(.5,-.5);}",
        "precision mediump float; varying mediump vec2 uv; uniform sampler2D atlas;"
        "void main(){gl_FragColor=vec4(texture2D(atlas,uv).rgb,1.);}"
    };
    U program=glCreateProgram(),texture;
    int ok=0;
    for(int i=0;i<2;i++){
        U shader=glCreateShader(i?0x8b30:0x8b31);
        surface_source(shader,!i,source[i],-1);
        glCompileShader(shader);
        glGetShaderiv(shader,0x8b81,&ok);
        if(!ok)return 0;
        glAttachShader(program,shader);
        glDeleteShader(shader);
    }
    glBindAttribLocation(program,0,"pos");
    glLinkProgram(program);
    glGetProgramiv(program,0x8b82,&ok);
    if(!ok)return 0;
    glUseProgram(program);
    glGenTextures(1,&texture);
    glBindTexture(TEX,texture);
    glTexParameteri(TEX,0x2801,0x2601);
    glTexParameteri(TEX,0x2800,0x2601);
    glTexParameteri(TEX,0x2802,0x812f);
    glTexParameteri(TEX,0x2803,0x812f);
    glTexImage2D(TEX,0,RGB,w,h,0,RGB,BYTE,NULL);
    glVertexAttribPointer(0,2,0x1406,0,0,quad);
    glEnableVertexAttribArray(0);
    surface_viewport(0,15,800,450);
    return !glGetError();
}

int panel_open(unsigned w, unsigned h, int probe) {
    sigset_t mask;
    sigemptyset(&mask);
    sigaddset(&mask,SIGALRM);
    if (pthread_sigmask(SIG_UNBLOCK,&mask,NULL) ||
        setenv("DASH_DISPLAY","kms",1) || !surface_open(800,480,probe)) return 0;
    if (!surface_rotated() || !setup(w,h)) goto fail;
    // Finish the initial modeset before establishing a playback epoch.
    glClear(0x4000);
    if (!surface_swap() || !kms_wait()) goto fail;
    return 1;
fail:
    surface_close();
    return 0;
}

int panel_upload(const uint8_t *rgb, unsigned w, unsigned h) {
    glClear(0x4000);
    glTexSubImage2D(TEX,0,0,0,w,h,RGB,BYTE,rgb);
    glDrawArrays(5,0,4);
    return !glGetError();
}

int panel_swap(void) { return surface_swap(); }

void panel_close(void) {
    kms_wait();
    surface_close();
}
