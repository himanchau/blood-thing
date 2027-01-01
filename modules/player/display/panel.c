// Fixed-size Xvfb capture for Dash's rotated KMS panel. The dial and Back are handled locally.
#define _GNU_SOURCE
#include "kms.h"
#include "surface.h"
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#ifdef __linux__
#include <sys/prctl.h>
#include <linux/input.h>
#endif

enum { W=480, H=288, START=3232, BYTES=W*H*4, FPS=24 };
static uint8_t raw[BYTES];
static volatile sig_atomic_t done;
static void stop(int sig) { (void)sig; done=1; }

#if defined(__linux__) || defined(PANEL_KEY_TEST)
static void toggle(void){
    struct stat st,actual;
    if(lstat("./commands",&st)||!S_ISFIFO(st.st_mode))return;
    int fd=open("./commands",O_WRONLY|O_NONBLOCK|O_NOFOLLOW|O_CLOEXEC);
    if(fd<0)return;
    if(!fstat(fd,&actual)&&S_ISFIFO(actual.st_mode)&&
       st.st_dev==actual.st_dev&&st.st_ino==actual.st_ino){
        ssize_t n=write(fd,"k",1);
        (void)n; // Never block or replay a failed command into a later session.
    }
    close(fd);
}

static void key_event(unsigned type,unsigned code,int value){
    static int held,dropped;
    if(type==EV_SYN){
        if(code==SYN_DROPPED){dropped=1;held=0;}
        if(code==SYN_REPORT)dropped=0;
    }else if(!dropped && type==EV_KEY){
        if(code==KEY_ESC && value==1)done=1;
        if(code==KEY_ENTER){
            if(value==1&&!held){held=1;toggle();}
            if(value==0)held=0;
        }
    }
}
#endif

#ifdef __linux__
static int open_keys(void){
    for(int i=0;i<32;i++){
        char path[32],name[80]={0};
        snprintf(path,sizeof path,"/dev/input/event%d",i);
        int fd=open(path,O_RDONLY|O_CLOEXEC|O_NOFOLLOW|O_NONBLOCK);
        if(fd<0)continue;
        struct input_id id;
        if(ioctl(fd,EVIOCGNAME(sizeof name-1),name)>=0&&!strcmp(name,"gpio-keys")&&
           ioctl(fd,EVIOCGID,&id)>=0&&id.bustype==BUS_HOST&&ioctl(fd,EVIOCGRAB,1)==0)return fd;
        close(fd);
    }
    return -1;
}
static void keys_tick(int fd){
    struct input_event events[16];
    ssize_t bytes=read(fd,events,sizeof events);
    if(bytes<0&&(errno==EAGAIN||errno==EINTR))return;
    if(bytes<=0||bytes%sizeof *events){done=1;return;}
    for(size_t i=0;!done&&i<(size_t)bytes/sizeof *events;i++){
        key_event(events[i].type,events[i].code,events[i].value);
    }
}
#else
static int open_keys(void){return -1;}
static void keys_tick(int fd){(void)fd;}
#endif

static uint64_t ns(void){
    struct timespec t;
    if(clock_gettime(CLOCK_MONOTONIC,&t)) _exit(9);
    return t.tv_sec*1000000000ull+t.tv_nsec;
}

// All path components must be real directories and the leaf a single-link
// regular file. Never follow links in a writable browser home directory.
static int open_frame(const char *path){
    if (!path || *path!='/' || strlen(path)>=PATH_MAX) return -1;
    int dir=open("/",O_RDONLY|O_DIRECTORY|O_CLOEXEC);
    char name[PATH_MAX];
    strcpy(name,path+1);
    char *p=name;
    while(dir>=0){
        char *slash=strchr(p,'/');
        if(slash)*slash=0;
        if(!*p||!strcmp(p,".")||!strcmp(p,"..")){close(dir);return -1;}
        int fd=openat(dir,p,O_RDONLY|O_CLOEXEC|O_NOFOLLOW|O_NONBLOCK|(slash?O_DIRECTORY:0));
        close(dir);
        if(!slash)return fd;
        p=slash+1;
        dir=fd;
    }
    return -1;
}

static int copy_at(int fd,void *dst,size_t len,off_t pos){
    unsigned char *p=dst;
    while(len){
        ssize_t n=pread(fd,p,len,pos);
        if(n<0 && errno==EINTR && !done)continue;
        if(n<=0)return 0;
        len-=n;p+=n;pos+=n;
    }
    return 1;
}

static int capture(int fd){
    struct stat st;
    uint32_t words[25];
    static const uint32_t expected[]={
        160,7,2,24,W,H,0,0,32,0,32,32,W*4,4,
        0xff0000,0xff00,0xff,8,256,256,W,H
    };
    if(fstat(fd,&st)||!S_ISREG(st.st_mode)||st.st_nlink!=1||
       st.st_size!=START+BYTES||!copy_at(fd,words,sizeof words,0))return 0;
    for(size_t i=0;i<sizeof expected/sizeof *expected;i++)
        if(ntohl(words[i])!=expected[i])return 0;
    // Use pread so truncation while Xvfb shuts down cannot cause SIGBUS.
    return copy_at(fd,raw,sizeof raw,START);
}

typedef unsigned U;
#define API(X) \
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

enum { TEX=0x0de1, RGBA=0x1908, BYTE=0x1401 };
static int setup(void){
    API(LOAD)
    static const float quad[]={-1,1, 1,1, -1,-1, 1,-1};
    const char *source[]={
        "attribute vec2 pos; varying mediump vec2 uv;"
        "void main(){gl_Position=vec4(pos,0.,1.);uv=vec2(.5)+pos*vec2(.5,-.5);}",
        "precision mediump float; varying mediump vec2 uv; uniform sampler2D atlas;"
        "void main(){gl_FragColor=vec4(texture2D(atlas,uv).bgr,1.);}"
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
    glTexImage2D(TEX,0,RGBA,W,H,0,RGBA,BYTE,NULL);
    glVertexAttribPointer(0,2,0x1406,0,0,quad);
    glEnableVertexAttribArray(0);
    surface_viewport(0,0,800,480);
    return !glGetError();
}

// At x=5k+2, y=5j+2 the bilinear sample lands on an exact source pixel.
// Read back a small lattice during offscreen probe to check rotation and RGB.
static int probe_pixels(void){
    uint8_t *p=malloc(800*480*4);
    if(!p)return 0;
    int ok=surface_read(0,0,800,480,p)&&!glGetError(),count=0,bad=0;
    if(ok)for(int y=2;y<480;y+=5)for(int x=2;x<800;x+=5){
        const uint8_t *out=p+4*((479-y)*800+x);
        const uint8_t *in=raw+4*((y*3/5)*W+x*3/5);
        for(int c=0;c<3;c++){
            bad+=abs((int)out[c]-in[2-c])>8;
            count++;
        }
    }
    free(p);
    printf("Probe mismatched components %d / %d\n",bad,count);
    return ok && bad*20<count;
}

static int render(int fd,int probe,unsigned seconds,int keys){
    if(!setup())return 4;
    uint64_t start=ns(),end=start+seconds*1000000000ull,tick=0,shown=0;
    while(!done && ns()<end){
        if(!probe && !(shown%12)){
            struct stat signal_file;
            if(stat("stop",&signal_file)||signal_file.st_size){done=1;break;}
        }
        if(keys>=0)keys_tick(keys);
        if(done)break;
        if(!capture(fd))return 5;
        glTexSubImage2D(TEX,0,0,0,W,H,RGBA,BYTE,raw);
        glDrawArrays(5,0,4);
        if(glGetError()||(probe&&!shown&&!probe_pixels()))return 6;
        if(!surface_swap())return 7;
        shown++;
        uint64_t now=ns();
        if(shown==1)printf("First swap %.1f ms\n",(now-start)/1e6);
        // Skip expired slots instead of accelerating to catch up.
        uint64_t slot=(now-start)*FPS/1000000000ull+1;
        if(slot>tick)tick=slot;
        uint64_t deadline=start+tick*1000000000ull/FPS;
        if(deadline>end)deadline=end;
        if(deadline>now){
            uint64_t dt=deadline-now;
            struct timespec t={dt/1000000000,dt%1000000000};
            while(nanosleep(&t,&t)&&errno==EINTR&&!done){}
        }
    }
    printf("Swaps %llu in %.3f s\n",(unsigned long long)shown,(ns()-start)/1e9);
    return kms_wait()&&(shown||done)?0:8;
}

int main(int argc,char **argv){
    setbuf(stdout,NULL);
    if(argc<3||argc>4)return 2;
    int probe=!strcmp(argv[1],"probe"),check=!strcmp(argv[1],"check");
    if(!probe&&!check&&strcmp(argv[1],"live"))return 2;
    unsigned seconds=probe?1:30;
    if(argc==4){
        if(probe||check||strlen(argv[3])>5||strspn(argv[3],"0123456789")!=strlen(argv[3]))return 2;
        seconds=(unsigned)atoi(argv[3]);
        if(!seconds||seconds>14400)return 2;
    }
    // Force the system pthread ABI into the process at startup, before
    // dynamically loading Mali, as the existing native Dash player does.
    sigset_t signals;
    sigemptyset(&signals);
    sigaddset(&signals,SIGINT);sigaddset(&signals,SIGTERM);
    sigaddset(&signals,SIGHUP);sigaddset(&signals,SIGALRM);
    if(pthread_sigmask(SIG_UNBLOCK,&signals,NULL))return 2;
    alarm(seconds+10);
    signal(SIGINT,stop);signal(SIGTERM,stop);signal(SIGHUP,stop);
#ifdef __linux__
    if(prctl(PR_SET_PDEATHSIG,SIGTERM)||getppid()==1)return 2;
#endif
    int fd=open_frame(argv[2]);
    if(fd<0||!capture(fd)){fprintf(stderr,"Invalid or unavailable Xvfb capture\n");return 3;}
    if(check){close(fd);puts("Valid XWD 480x288 BGRX");return 0;}
    // Keep display startup identical to the known-good KMS player. Leave
    // low file descriptors free for DRM, then reopen and revalidate the XWD.
    close(fd);
    if(setenv("DASH_DISPLAY","kms",0)||strcmp(getenv("DASH_DISPLAY"),"kms"))return 4;
    puts("Panel r3 starting KMS");
    if(!surface_open(800,480,probe))return 4;
    fd=open_frame(argv[2]);
    if(fd<0){surface_close();return 3;}
    int keys=-1;
    if(!probe){
        signal(SIGPIPE,SIG_IGN);
        keys=open_keys();
        if(keys<0){fprintf(stderr,"gpio-keys unavailable\n");close(fd);surface_close();return 9;}
    }
    int status=surface_rotated()?render(fd,probe,seconds,keys):4;
    if(keys>=0)close(keys); // Closing releases the exclusive evdev grab.
    surface_close();
    close(fd);
    return status;
}
