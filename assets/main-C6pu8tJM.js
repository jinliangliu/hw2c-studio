import{$ as e,A as t,B as n,C as r,E as i,F as a,J as o,K as s,L as c,M as l,N as u,P as d,Q as f,R as p,T as ee,U as m,X as te,Y as h,a as ne,at as g,b as _,g as v,h as re,i as ie,it as y,j as b,k as x,l as S,n as ae,nt as C,o as w,ot as T,p as oe,r as se,rt as ce,s as le,st as E,t as ue,tt as de,u as fe,v as pe,w as me,x as D,y as he,z as ge}from"./three.module-B67XWF92.js";var O={name:`CopyShader`,uniforms:{tDiffuse:{value:null},opacity:{value:1}},vertexShader:`

		varying vec2 vUv;

		void main() {

			vUv = uv;
			gl_Position = projectionMatrix * modelViewMatrix * vec4( position, 1.0 );

		}`,fragmentShader:`

		uniform float opacity;

		uniform sampler2D tDiffuse;

		varying vec2 vUv;

		void main() {

			vec4 texel = texture2D( tDiffuse, vUv );
			gl_FragColor = opacity * texel;


		}`},k=class{constructor(){this.isPass=!0,this.enabled=!0,this.needsSwap=!0,this.clear=!1,this.renderToScreen=!1}setSize(){}render(){console.error(`THREE.Pass: .render() must be implemented in derived pass.`)}dispose(){}},_e=new d(-1,1,1,-1,0,1),A=new class extends ne{constructor(){super(),this.setAttribute(`position`,new v([-1,3,0,-1,-1,0,3,-1,0],3)),this.setAttribute(`uv`,new v([0,2,0,0,2,0],2))}},j=class{constructor(e){this._mesh=new x(A,e)}dispose(){this._mesh.geometry.dispose()}render(e){e.render(this._mesh,_e)}get material(){return this._mesh.material}set material(e){this._mesh.material=e}},M=class extends k{constructor(e,t=`tDiffuse`){super(),this.textureID=t,this.uniforms=null,this.material=null,e instanceof h?(this.uniforms=e.uniforms,this.material=e):e&&(this.uniforms=y.clone(e.uniforms),this.material=new h({name:e.name===void 0?`unspecified`:e.name,defines:Object.assign({},e.defines),uniforms:this.uniforms,vertexShader:e.vertexShader,fragmentShader:e.fragmentShader})),this._fsQuad=new j(this.material)}render(e,t,n){this.uniforms[this.textureID]&&(this.uniforms[this.textureID].value=n.texture),this._fsQuad.material=this.material,this.renderToScreen?(e.setRenderTarget(null),this._fsQuad.render(e)):(e.setRenderTarget(t),this.clear&&e.clear(e.autoClearColor,e.autoClearDepth,e.autoClearStencil),this._fsQuad.render(e))}dispose(){this.material.dispose(),this._fsQuad.dispose()}},N=class extends k{constructor(e,t){super(),this.scene=e,this.camera=t,this.clear=!0,this.needsSwap=!1,this.inverse=!1}render(e,t,n){let r=e.getContext(),i=e.state;i.buffers.color.setMask(!1),i.buffers.depth.setMask(!1),i.buffers.color.setLocked(!0),i.buffers.depth.setLocked(!0);let a,o;this.inverse?(a=0,o=1):(a=1,o=0),i.buffers.stencil.setTest(!0),i.buffers.stencil.setOp(r.REPLACE,r.REPLACE,r.REPLACE),i.buffers.stencil.setFunc(r.ALWAYS,a,4294967295),i.buffers.stencil.setClear(o),i.buffers.stencil.setLocked(!0),e.setRenderTarget(n),this.clear&&e.clear(),e.render(this.scene,this.camera),e.setRenderTarget(t),this.clear&&e.clear(),e.render(this.scene,this.camera),i.buffers.color.setLocked(!1),i.buffers.depth.setLocked(!1),i.buffers.color.setMask(!0),i.buffers.depth.setMask(!0),i.buffers.stencil.setLocked(!1),i.buffers.stencil.setFunc(r.EQUAL,1,4294967295),i.buffers.stencil.setOp(r.KEEP,r.KEEP,r.KEEP),i.buffers.stencil.setLocked(!0)}},ve=class extends k{constructor(){super(),this.needsSwap=!1}render(e){e.state.buffers.stencil.setLocked(!1),e.state.buffers.stencil.setTest(!1)}},ye=class{constructor(e,t){if(this.renderer=e,this._pixelRatio=e.getPixelRatio(),t===void 0){let n=e.getSize(new g);this._width=n.width,this._height=n.height,t=new E(this._width*this._pixelRatio,this._height*this._pixelRatio,{type:D}),t.texture.name=`EffectComposer.rt1`}else this._width=t.width,this._height=t.height;this.renderTarget1=t,this.renderTarget2=t.clone(),this.renderTarget2.texture.name=`EffectComposer.rt2`,this.writeBuffer=this.renderTarget1,this.readBuffer=this.renderTarget2,this.renderToScreen=!0,this.passes=[],this.copyPass=new M(O),this.copyPass.material.blending=0,this.timer=new de}swapBuffers(){let e=this.readBuffer;this.readBuffer=this.writeBuffer,this.writeBuffer=e}addPass(e){this.passes.push(e),e.setSize(this._width*this._pixelRatio,this._height*this._pixelRatio)}insertPass(e,t){this.passes.splice(t,0,e),e.setSize(this._width*this._pixelRatio,this._height*this._pixelRatio)}removePass(e){let t=this.passes.indexOf(e);t!==-1&&this.passes.splice(t,1)}isLastEnabledPass(e){for(let t=e+1;t<this.passes.length;t++)if(this.passes[t].enabled)return!1;return!0}render(e){this.timer.update(),e===void 0&&(e=this.timer.getDelta());let t=this.renderer.getRenderTarget(),n=!1;for(let t=0,r=this.passes.length;t<r;t++){let r=this.passes[t];if(r.enabled!==!1){if(r.renderToScreen=this.renderToScreen&&this.isLastEnabledPass(t),r.render(this.renderer,this.writeBuffer,this.readBuffer,e,n),r.needsSwap){if(n){let t=this.renderer.getContext(),n=this.renderer.state.buffers.stencil;n.setFunc(t.NOTEQUAL,1,4294967295),this.copyPass.render(this.renderer,this.writeBuffer,this.readBuffer,e),n.setFunc(t.EQUAL,1,4294967295)}this.swapBuffers()}N!==void 0&&(r instanceof N?n=!0:r instanceof ve&&(n=!1))}}this.renderer.setRenderTarget(t)}reset(e){if(e===void 0){let t=this.renderer.getSize(new g);this._pixelRatio=this.renderer.getPixelRatio(),this._width=t.width,this._height=t.height,e=this.renderTarget1.clone(),e.setSize(this._width*this._pixelRatio,this._height*this._pixelRatio)}this.renderTarget1.dispose(),this.renderTarget2.dispose(),this.renderTarget1=e,this.renderTarget2=e.clone(),this.writeBuffer=this.renderTarget1,this.readBuffer=this.renderTarget2}setSize(e,t){this._width=e,this._height=t;let n=this._width*this._pixelRatio,r=this._height*this._pixelRatio;this.renderTarget1.setSize(n,r),this.renderTarget2.setSize(n,r);for(let e=0;e<this.passes.length;e++)this.passes[e].setSize(n,r)}setPixelRatio(e){this._pixelRatio=e,this.setSize(this._width,this._height)}dispose(){this.renderTarget1.dispose(),this.renderTarget2.dispose(),this.copyPass.dispose()}},be=class extends k{constructor(e,t,n=null,r=null,i=null){super(),this.scene=e,this.camera=t,this.overrideMaterial=n,this.clearColor=r,this.clearAlpha=i,this.clear=!0,this.clearDepth=!1,this.needsSwap=!1,this.isRenderPass=!0,this._oldClearColor=new S}render(e,t,n){let r=e.autoClear;e.autoClear=!1;let i,a;this.overrideMaterial!==null&&(a=this.scene.overrideMaterial,this.scene.overrideMaterial=this.overrideMaterial),this.clearColor!==null&&(e.getClearColor(this._oldClearColor),e.setClearColor(this.clearColor,e.getClearAlpha())),this.clearAlpha!==null&&(i=e.getClearAlpha(),e.setClearAlpha(this.clearAlpha)),this.clearDepth==1&&e.clearDepth(),e.setRenderTarget(this.renderToScreen?null:n),this.clear===!0&&e.clear(e.autoClearColor,e.autoClearDepth,e.autoClearStencil),e.render(this.scene,this.camera),this.clearColor!==null&&e.setClearColor(this._oldClearColor),this.clearAlpha!==null&&e.setClearAlpha(i),this.overrideMaterial!==null&&(this.scene.overrideMaterial=a),e.autoClear=r}},xe={name:`LuminosityHighPassShader`,uniforms:{tDiffuse:{value:null},luminosityThreshold:{value:1},smoothWidth:{value:1},defaultColor:{value:new S(0)},defaultOpacity:{value:0}},vertexShader:`

		varying vec2 vUv;

		void main() {

			vUv = uv;

			gl_Position = projectionMatrix * modelViewMatrix * vec4( position, 1.0 );

		}`,fragmentShader:`

		uniform sampler2D tDiffuse;
		uniform vec3 defaultColor;
		uniform float defaultOpacity;
		uniform float luminosityThreshold;
		uniform float smoothWidth;

		varying vec2 vUv;

		void main() {

			vec4 texel = texture2D( tDiffuse, vUv );

			float v = luminance( texel.xyz );

			vec4 outputColor = vec4( defaultColor.rgb, defaultOpacity );

			float alpha = smoothstep( luminosityThreshold, luminosityThreshold + smoothWidth, v );

			gl_FragColor = mix( outputColor, texel, alpha );

		}`},Se=class e extends k{constructor(e,n=1,r,i){super(),this.strength=n,this.radius=r,this.threshold=i,this.resolution=e===void 0?new g(256,256):new g(e.x,e.y),this.clearColor=new S(0,0,0),this.needsSwap=!1,this.renderTargetsHorizontal=[],this.renderTargetsVertical=[],this.nMips=5;let a=Math.round(this.resolution.x/2),o=Math.round(this.resolution.y/2);this.renderTargetBright=new E(a,o,{type:D,depthBuffer:!1}),this.renderTargetBright.texture.name=`UnrealBloomPass.bright`,this.renderTargetBright.texture.generateMipmaps=!1;for(let e=0;e<this.nMips;e++){let t=new E(a,o,{type:D,depthBuffer:!1});t.texture.name=`UnrealBloomPass.h`+e,t.texture.generateMipmaps=!1,this.renderTargetsHorizontal.push(t);let n=new E(a,o,{type:D,depthBuffer:!1});n.texture.name=`UnrealBloomPass.v`+e,n.texture.generateMipmaps=!1,this.renderTargetsVertical.push(n),a=Math.round(a/2),o=Math.round(o/2)}let s=xe;this.highPassUniforms=y.clone(s.uniforms),this.highPassUniforms.luminosityThreshold.value=i,this.highPassUniforms.smoothWidth.value=.01,this.materialHighPassFilter=new h({uniforms:this.highPassUniforms,vertexShader:s.vertexShader,fragmentShader:s.fragmentShader}),this.separableBlurMaterials=[];let c=[6,10,14,18,22];a=Math.round(this.resolution.x/2),o=Math.round(this.resolution.y/2);for(let e=0;e<this.nMips;e++)this.separableBlurMaterials.push(this._getSeparableBlurMaterial(c[e])),this.separableBlurMaterials[e].uniforms.invSize.value=new g(1/a,1/o),a=Math.round(a/2),o=Math.round(o/2);this.compositeMaterial=this._getCompositeMaterial(this.nMips),this.compositeMaterial.uniforms.blurTexture1.value=this.renderTargetsVertical[0].texture,this.compositeMaterial.uniforms.blurTexture2.value=this.renderTargetsVertical[1].texture,this.compositeMaterial.uniforms.blurTexture3.value=this.renderTargetsVertical[2].texture,this.compositeMaterial.uniforms.blurTexture4.value=this.renderTargetsVertical[3].texture,this.compositeMaterial.uniforms.blurTexture5.value=this.renderTargetsVertical[4].texture,this.compositeMaterial.uniforms.bloomStrength.value=n,this.compositeMaterial.uniforms.bloomRadius.value=.1;let l=[1,.8,.6,.4,.2];this.compositeMaterial.uniforms.bloomFactors.value=l,this.bloomTintColors=[new T(1,1,1),new T(1,1,1),new T(1,1,1),new T(1,1,1),new T(1,1,1)],this.compositeMaterial.uniforms.bloomTintColors.value=this.bloomTintColors,this.copyUniforms=y.clone(O.uniforms),this.blendMaterial=new h({uniforms:this.copyUniforms,vertexShader:O.vertexShader,fragmentShader:O.fragmentShader,premultipliedAlpha:!0,blending:2,depthTest:!1,depthWrite:!1,transparent:!0}),this._oldClearColor=new S,this._oldClearAlpha=1,this._basic=new t,this._fsQuad=new j(null)}dispose(){for(let e=0;e<this.renderTargetsHorizontal.length;e++)this.renderTargetsHorizontal[e].dispose();for(let e=0;e<this.renderTargetsVertical.length;e++)this.renderTargetsVertical[e].dispose();this.renderTargetBright.dispose();for(let e=0;e<this.separableBlurMaterials.length;e++)this.separableBlurMaterials[e].dispose();this.compositeMaterial.dispose(),this.blendMaterial.dispose(),this._basic.dispose(),this._fsQuad.dispose()}setSize(e,t){let n=Math.round(e/2),r=Math.round(t/2);this.renderTargetBright.setSize(n,r);for(let e=0;e<this.nMips;e++)this.renderTargetsHorizontal[e].setSize(n,r),this.renderTargetsVertical[e].setSize(n,r),this.separableBlurMaterials[e].uniforms.invSize.value=new g(1/n,1/r),n=Math.round(n/2),r=Math.round(r/2)}render(t,n,r,i,a){t.getClearColor(this._oldClearColor),this._oldClearAlpha=t.getClearAlpha();let o=t.autoClear;t.autoClear=!1,t.setClearColor(this.clearColor,0),a&&t.state.buffers.stencil.setTest(!1),this.renderToScreen&&(this._fsQuad.material=this._basic,this._basic.map=r.texture,t.setRenderTarget(null),t.clear(),this._fsQuad.render(t)),this.highPassUniforms.tDiffuse.value=r.texture,this.highPassUniforms.luminosityThreshold.value=this.threshold,this._fsQuad.material=this.materialHighPassFilter,t.setRenderTarget(this.renderTargetBright),t.clear(),this._fsQuad.render(t);let s=this.renderTargetBright;for(let n=0;n<this.nMips;n++)this._fsQuad.material=this.separableBlurMaterials[n],this.separableBlurMaterials[n].uniforms.colorTexture.value=s.texture,this.separableBlurMaterials[n].uniforms.direction.value=e.BlurDirectionX,t.setRenderTarget(this.renderTargetsHorizontal[n]),t.clear(),this._fsQuad.render(t),this.separableBlurMaterials[n].uniforms.colorTexture.value=this.renderTargetsHorizontal[n].texture,this.separableBlurMaterials[n].uniforms.direction.value=e.BlurDirectionY,t.setRenderTarget(this.renderTargetsVertical[n]),t.clear(),this._fsQuad.render(t),s=this.renderTargetsVertical[n];this._fsQuad.material=this.compositeMaterial,this.compositeMaterial.uniforms.bloomStrength.value=this.strength,this.compositeMaterial.uniforms.bloomRadius.value=this.radius,this.compositeMaterial.uniforms.bloomTintColors.value=this.bloomTintColors,t.setRenderTarget(this.renderTargetsHorizontal[0]),t.clear(),this._fsQuad.render(t),this._fsQuad.material=this.blendMaterial,this.copyUniforms.tDiffuse.value=this.renderTargetsHorizontal[0].texture,a&&t.state.buffers.stencil.setTest(!0),this.renderToScreen?(t.setRenderTarget(null),this._fsQuad.render(t)):(t.setRenderTarget(r),this._fsQuad.render(t)),t.setClearColor(this._oldClearColor,this._oldClearAlpha),t.autoClear=o}_getSeparableBlurMaterial(e){let t=[],n=e/3;for(let r=0;r<e;r++)t.push(.39894*Math.exp(-.5*r*r/(n*n))/n);let r=[],i=[];for(let n=1;n<e;n+=2){let a=t[n],o=n+1<e?t[n+1]:0,s=a+o;r.push((n*a+(n+1)*o)/s),i.push(s)}return new h({defines:{KERNEL_PAIRS:r.length},uniforms:{colorTexture:{value:null},invSize:{value:new g(.5,.5)},direction:{value:new g(.5,.5)},centerWeight:{value:t[0]},gaussianOffsets:{value:r},gaussianWeights:{value:i}},vertexShader:`

				varying vec2 vUv;

				void main() {

					vUv = uv;
					gl_Position = projectionMatrix * modelViewMatrix * vec4( position, 1.0 );

				}`,fragmentShader:`

				#include <common>

				varying vec2 vUv;

				uniform sampler2D colorTexture;
				uniform vec2 invSize;
				uniform vec2 direction;
				uniform float centerWeight;
				uniform float gaussianOffsets[KERNEL_PAIRS];
				uniform float gaussianWeights[KERNEL_PAIRS];

				void main() {

					vec3 diffuseSum = texture2D( colorTexture, vUv ).rgb * centerWeight;

					for ( int i = 0; i < KERNEL_PAIRS; i ++ ) {

						vec2 uvOffset = direction * invSize * gaussianOffsets[ i ];
						vec3 sample1 = texture2D( colorTexture, vUv + uvOffset ).rgb;
						vec3 sample2 = texture2D( colorTexture, vUv - uvOffset ).rgb;
						diffuseSum += ( sample1 + sample2 ) * gaussianWeights[ i ];

					}

					gl_FragColor = vec4( diffuseSum, 1.0 );

				}`})}_getCompositeMaterial(e){return new h({defines:{NUM_MIPS:e},uniforms:{blurTexture1:{value:null},blurTexture2:{value:null},blurTexture3:{value:null},blurTexture4:{value:null},blurTexture5:{value:null},bloomStrength:{value:1},bloomFactors:{value:null},bloomTintColors:{value:null},bloomRadius:{value:0}},vertexShader:`

				varying vec2 vUv;

				void main() {

					vUv = uv;
					gl_Position = projectionMatrix * modelViewMatrix * vec4( position, 1.0 );

				}`,fragmentShader:`

				varying vec2 vUv;

				uniform sampler2D blurTexture1;
				uniform sampler2D blurTexture2;
				uniform sampler2D blurTexture3;
				uniform sampler2D blurTexture4;
				uniform sampler2D blurTexture5;
				uniform float bloomStrength;
				uniform float bloomRadius;
				uniform float bloomFactors[NUM_MIPS];
				uniform vec3 bloomTintColors[NUM_MIPS];

				float lerpBloomFactor( const in float factor ) {

					float mirrorFactor = 1.2 - factor;
					return mix( factor, mirrorFactor, bloomRadius );

				}

				void main() {

					// 3.0 for backwards compatibility with previous alpha-based intensity
					vec3 bloom = 3.0 * bloomStrength * (
						lerpBloomFactor( bloomFactors[ 0 ] ) * bloomTintColors[ 0 ] * texture2D( blurTexture1, vUv ).rgb +
						lerpBloomFactor( bloomFactors[ 1 ] ) * bloomTintColors[ 1 ] * texture2D( blurTexture2, vUv ).rgb +
						lerpBloomFactor( bloomFactors[ 2 ] ) * bloomTintColors[ 2 ] * texture2D( blurTexture3, vUv ).rgb +
						lerpBloomFactor( bloomFactors[ 3 ] ) * bloomTintColors[ 3 ] * texture2D( blurTexture4, vUv ).rgb +
						lerpBloomFactor( bloomFactors[ 4 ] ) * bloomTintColors[ 4 ] * texture2D( blurTexture5, vUv ).rgb
					);

					float bloomAlpha = max( bloom.r, max( bloom.g, bloom.b ) );
					gl_FragColor = vec4( bloom, bloomAlpha );

				}`})}};Se.BlurDirectionX=new g(1,0),Se.BlurDirectionY=new g(0,1);var P={name:`OutputShader`,uniforms:{tDiffuse:{value:null},toneMappingExposure:{value:1}},vertexShader:`
		precision highp float;

		uniform mat4 modelViewMatrix;
		uniform mat4 projectionMatrix;

		attribute vec3 position;
		attribute vec2 uv;

		varying vec2 vUv;

		void main() {

			vUv = uv;
			gl_Position = projectionMatrix * modelViewMatrix * vec4( position, 1.0 );

		}`,fragmentShader:`

		precision highp float;

		uniform sampler2D tDiffuse;

		#include <tonemapping_pars_fragment>
		#include <colorspace_pars_fragment>

		varying vec2 vUv;

		void main() {

			gl_FragColor = texture2D( tDiffuse, vUv );

			// tone mapping

			#ifdef LINEAR_TONE_MAPPING

				gl_FragColor.rgb = LinearToneMapping( gl_FragColor.rgb );

			#elif defined( REINHARD_TONE_MAPPING )

				gl_FragColor.rgb = ReinhardToneMapping( gl_FragColor.rgb );

			#elif defined( CINEON_TONE_MAPPING )

				gl_FragColor.rgb = CineonToneMapping( gl_FragColor.rgb );

			#elif defined( ACES_FILMIC_TONE_MAPPING )

				gl_FragColor.rgb = ACESFilmicToneMapping( gl_FragColor.rgb );

			#elif defined( AGX_TONE_MAPPING )

				gl_FragColor.rgb = AgXToneMapping( gl_FragColor.rgb );

			#elif defined( NEUTRAL_TONE_MAPPING )

				gl_FragColor.rgb = NeutralToneMapping( gl_FragColor.rgb );

			#elif defined( CUSTOM_TONE_MAPPING )

				gl_FragColor.rgb = CustomToneMapping( gl_FragColor.rgb );

			#endif

			// color space

			#ifdef SRGB_TRANSFER

				gl_FragColor = sRGBTransferOETF( gl_FragColor );

			#endif

		}`},Ce=class extends k{constructor(){super(),this.isOutputPass=!0,this.uniforms=y.clone(P.uniforms),this.material=new m({name:P.name,uniforms:this.uniforms,vertexShader:P.vertexShader,fragmentShader:P.fragmentShader}),this._fsQuad=new j(this.material),this._outputColorSpace=null,this._toneMapping=null}render(e,t,n){this.uniforms.tDiffuse.value=n.texture,this.uniforms.toneMappingExposure.value=e.toneMappingExposure,(this._outputColorSpace!==e.outputColorSpace||this._toneMapping!==e.toneMapping)&&(this._outputColorSpace=e.outputColorSpace,this._toneMapping=e.toneMapping,this.material.defines={},fe.getTransfer(this._outputColorSpace)===`srgb`&&(this.material.defines.SRGB_TRANSFER=``),this._toneMapping===1?this.material.defines.LINEAR_TONE_MAPPING=``:this._toneMapping===2?this.material.defines.REINHARD_TONE_MAPPING=``:this._toneMapping===3?this.material.defines.CINEON_TONE_MAPPING=``:this._toneMapping===4?this.material.defines.ACES_FILMIC_TONE_MAPPING=``:this._toneMapping===6?this.material.defines.AGX_TONE_MAPPING=``:this._toneMapping===7?this.material.defines.NEUTRAL_TONE_MAPPING=``:this._toneMapping===5&&(this.material.defines.CUSTOM_TONE_MAPPING=``),this.material.needsUpdate=!0),this.renderToScreen===!0?(e.setRenderTarget(null),this._fsQuad.render(e)):(e.setRenderTarget(t),this.clear&&e.clear(e.autoClearColor,e.autoClearDepth,e.autoClearStencil),this._fsQuad.render(e))}dispose(){this.material.dispose(),this._fsQuad.dispose()}},F={cyan:2282478,magenta:16723607,purple:11032055,blue:3900150,green:1096065,amber:16096779},I={hero:{pos:[2.5,1.9,6.4],look:[-1.9,0,0],spin:.12,tint:F.cyan},positioning:{pos:[-3.2,1.5,6],look:[0,0,0],spin:.1,tint:F.cyan},features:{pos:[3.4,2.4,5.6],look:[0,0,0],spin:.14,tint:F.magenta},flow:{pos:[.2,3.4,6.2],look:[0,0,0],spin:.12,tint:F.purple},pomodoro:{pos:[2.6,1.6,6.2],look:[0,0,0],spin:.14,tint:F.amber},project:{pos:[-2.6,2,6],look:[0,0,0],spin:.08,tint:F.blue}},we={pins:{pos:[.1,4.6,4.2],look:[0,0,0],tint:F.cyan},tasks:{pos:[4.6,1.2,4.4],look:[0,0,0],tint:F.green},luigi:{pos:[-4.6,1.2,4.4],look:[0,0,0],tint:F.magenta},project:{pos:[0,1,4.2],look:[0,0,0],tint:F.blue},eda:{pos:[-3.2,3.8,5],look:[0,0,0],tint:F.cyan},debug:{pos:[4.8,.3,3.8],look:[0,0,0],tint:F.amber}};function Te(){let e=document.createElement(`canvas`);e.width=e.height=256;let t=e.getContext(`2d`);t.fillStyle=`#050b14`,t.fillRect(0,0,256,256),t.strokeStyle=`rgba(34,211,238,0.55)`,t.lineWidth=2;for(let e=0;e<26;e++){let n=16+e*37%224,r=16+e*61%224,i=e%2==0,a=26+e*19%54;t.beginPath(),t.moveTo(n,r),i?(t.lineTo(n+a,r),t.lineTo(n+a+12,r+12)):(t.lineTo(n,r+a),t.lineTo(n+12,r+a+12)),t.stroke(),t.fillStyle=e%3==0?`#ff2e97`:`#22d3ee`,t.beginPath(),t.arc(n,r,2.6,0,Math.PI*2),t.fill()}t.strokeStyle=`rgba(255,46,151,0.7)`,t.lineWidth=3,t.strokeRect(86,86,84,84),t.strokeStyle=`rgba(34,211,238,0.4)`,t.lineWidth=1,t.strokeRect(62,62,132,132);let n=new w(e);return n.colorSpace=s,n}function Ee(e,t){let n=document.createElement(`canvas`);n.width=128,n.height=128;let r=n.getContext(`2d`);return r.fillStyle=`#071321`,r.fillRect(0,0,128,128),r.strokeStyle=t,r.lineWidth=6,r.strokeRect(5,5,118,118),r.fillStyle=t,r.font=`bold 34px monospace`,r.textAlign=`center`,r.textBaseline=`middle`,r.fillText(e,64,64),new w(n)}function De(){let e=document.createElement(`canvas`);e.width=16,e.height=128;let t=e.getContext(`2d`),n=t.createLinearGradient(0,0,0,128);return n.addColorStop(0,`rgba(255,255,255,0)`),n.addColorStop(.25,`rgba(255,255,255,0.35)`),n.addColorStop(.75,`rgba(255,255,255,0.55)`),n.addColorStop(1,`rgba(255,255,255,0)`),t.fillStyle=n,t.fillRect(0,0,16,128),new w(e)}function Oe(){let e=document.createElement(`canvas`);e.width=e.height=128;let t=e.getContext(`2d`),n=t.createRadialGradient(64,64,2,64,64,64);return n.addColorStop(0,`rgba(255,255,255,0.95)`),n.addColorStop(.25,`rgba(255,255,255,0.45)`),n.addColorStop(.6,`rgba(255,255,255,0.12)`),n.addColorStop(1,`rgba(255,255,255,0)`),t.fillStyle=n,t.fillRect(0,0,128,128),new w(e)}function ke(s){let d=window.matchMedia(`(max-width: 780px)`).matches;d&&(I.hero={...I.hero,pos:[2.4,1.5,6.9],look:[-.4,1.08,0]});let m;try{m=new ue({canvas:s,antialias:!0,alpha:!1,powerPreference:`high-performance`})}catch{return document.body.classList.add(`no-webgl`),{setPhase(){},setFocus(){},pulseSignal(){},setPomodoroPhase(){},setPaused(){},isPaused:()=>!0,dispose(){}}}let h=window.matchMedia(`(prefers-reduced-motion: reduce)`).matches;m.setPixelRatio(Math.min(window.devicePixelRatio||1,d?1.5:2)),m.setSize(window.innerWidth,window.innerHeight,!1),m.toneMapping=4,m.toneMappingExposure=.92;let v=new o;v.background=new S(461844),v.fog=new pe(461844,.038);let y=new a(42,window.innerWidth/window.innerHeight,.1,100);y.position.set(...I.hero.pos);let w=null,E=null;d||(w=new ye(m),w.addPass(new be(v,y)),E=new Se(new g(window.innerWidth,window.innerHeight),.38,.3,.62),w.addPass(E),w.addPass(new Ce)),v.add(new ae(6333946,.5));let de=new p(F.cyan,46,24);de.position.set(3,4,5),v.add(de);let fe=new p(F.magenta,34,20);fe.position.set(-4,1.5,-3),v.add(fe);let D=new p(F.purple,22,14);D.position.set(0,-1.8,0),v.add(D);let O=new _;d&&O.scale.setScalar(.78),v.add(O);let k=Oe(),_e=Te();function A(t,n,r=.65){let i=new f(new e({map:k,color:t,transparent:!0,opacity:r,blending:2,depthWrite:!1}));return i.scale.set(n,n,1),i}let j=new he(22,44,F.cyan,1461859);j.position.y=-.56,j.material.transparent=!0,j.material.opacity=.22,v.add(j);let M=new he(22,11,F.magenta,F.magenta);M.position.y=-.555,M.material.transparent=!0,M.material.opacity=.1,v.add(M);let N=new x(new se(6.2,.12,6.2),new b({color:464422,roughness:.7,metalness:.35}));N.position.y=-.42,O.add(N);let ve=new i(new re(N.geometry),new ee({color:F.cyan,transparent:!0,opacity:.85}));ve.position.copy(N.position),O.add(ve);let xe=A(F.cyan,7.5,.1);xe.position.y=-.45,O.add(xe);let P=new x(new se(2.5,.34,2.5),new b({color:593432,roughness:.3,metalness:.6}));P.position.y=-.16,O.add(P);let ke=new i(new re(P.geometry),new ee({color:F.magenta,transparent:!0,opacity:.95}));ke.position.copy(P.position),O.add(ke);let Ae=new b({color:727598,map:_e,emissive:F.cyan,emissiveMap:_e,emissiveIntensity:.85,roughness:.18,metalness:.7}),je=new x(new se(1.55,.04,1.55),Ae);je.position.y=.03,O.add(je);let Me=A(F.cyan,2.6,.26);Me.position.y=.12,O.add(Me);let L=new _;L.position.y=.46,O.add(L);let Ne=new t({color:F.cyan,wireframe:!0,transparent:!0,opacity:.9}),Pe=new x(new r(.2,1),Ne);L.add(Pe);let Fe=new x(new r(.1,0),new t({color:F.magenta}));L.add(Fe);let R=A(F.cyan,1.1,.28);L.add(R);let z=[];for(let e=0;e<2;e++){let n=new x(new C(.48+e*.18,.012,8,72),new t({color:e?F.magenta:F.cyan,transparent:!0,opacity:.75}));n.rotation.x=e?Math.PI/3:Math.PI/2.2,n.rotation.y=e?.4:-.3,L.add(n),z.push(n)}let Ie=[];for(let e of[-1,1])for(let n of[-1,1]){let r=new x(new oe(.008,.008,1.1,6),new t({color:F.magenta,transparent:!0,opacity:.55,blending:2}));r.position.set(e*1.18,.4,n*1.18),O.add(r),Ie.push(r)}let B=new me(new se(.22,.06,.075),new t({color:16777215,toneMapped:!1}),64),V=new l,Le=[],Re=0;for(let e=0;e<4;e++)for(let t=0;t<16;t++){let n=(t-7.5)*.145,r,i,a=0;e===0&&(r=n,i=1.36),e===1&&(r=1.36,i=-n,a=Math.PI/2),e===2&&(r=-n,i=-1.36),e===3&&(r=-1.36,i=n,a=Math.PI/2),V.position.set(r,-.16,i),V.rotation.y=a,V.updateMatrix(),B.setMatrixAt(Re,V.matrix),Le.push({x:r,z:i}),Re++}B.instanceMatrix.needsUpdate=!0,O.add(B);let ze=[{key:`KEY1`,pos:[-1.5,-.2,2.45],pin:[-.58,-.12,1.36],color:F.cyan},{key:`KEY2`,pos:[0,-.2,2.45],pin:[0,-.12,1.36],color:F.green},{key:`WKUP`,pos:[1.5,-.2,2.45],pin:[.58,-.12,1.36],color:F.amber}],H={},Be=[],Ve=[];ze.forEach((e,n)=>{let r=new _;r.position.set(...e.pos),O.add(r);let i=new x(new oe(.28,.32,.12,6),new b({color:857894,metalness:.7,roughness:.3}));r.add(i);let a=new x(new C(.29,.018,8,32),new t({color:e.color,toneMapped:!1}));a.rotation.x=Math.PI/2,a.position.y=.07,r.add(a);let o=new x(new oe(.24,.26,.18,6),new b({color:e.color,emissive:e.color,emissiveIntensity:.55,metalness:.4,roughness:.25}));o.position.y=.14,r.add(o);let s=`#`+e.color.toString(16).padStart(6,`0`),l=new x(new c(.34,.34),new t({map:Ee(e.key,s),transparent:!0,toneMapped:!1}));l.rotation.x=-Math.PI/2,l.position.y=.235,r.add(l);let u=A(e.color,.9,.22);u.position.y=.16,r.add(u),H[e.key]={cap:o,halo:u};let d=new le([new T(e.pos[0],-.26,e.pos[2]-.15),new T((e.pos[0]+e.pin[0])/2,-.3,(e.pos[2]+e.pin[2])/2),new T(e.pin[0],-.2,e.pin[2])]),f=new x(new ce(d,24,.028,6,!1),new t({color:e.color,transparent:!0,opacity:.75,toneMapped:!1}));O.add(f),Be.push(f);for(let r=0;r<2;r++){let i=new x(new te(.065,8,8),new t({color:e.color,toneMapped:!1}));O.add(i),Ve.push({mesh:i,curve:d,offset:(r/2+n*.17)%1})}});let U=new _;U.position.set(2.35,-.2,0),O.add(U);let He=new x(new oe(.22,.28,.14,8),new b({color:857894,metalness:.7,roughness:.3}));U.add(He);let W=De(),G=new t({color:F.magenta,map:W,transparent:!0,opacity:.72,side:2,depthWrite:!1,toneMapped:!1}),K=new x(new c(.34,1.4),G);K.position.y=.78,U.add(K);let q=new x(new c(.34,1.4),G);q.rotation.y=Math.PI/2,q.position.y=.78,U.add(q);let J=new x(new te(.1,12,12),new t({color:F.magenta,toneMapped:!1}));J.position.y=.2,U.add(J);let Y=A(F.magenta,.95,.26);Y.position.y=.3,U.add(Y),H.LED={cap:J,halo:Y};let X=new _;O.add(X);let Ue=[F.cyan,F.magenta,F.green,F.purple,F.amber,F.blue];for(let e=0;e<6;e++){let n=e/6*Math.PI*2,r=new x(new se(.52,.05,.28),new t({color:Ue[e],transparent:!0,opacity:.85,toneMapped:!1}));r.position.set(Math.cos(n)*2.35,.32+Math.sin(n*2)*.12,Math.sin(n)*2.35),r.rotation.y=-n,X.add(r)}let We=new x(new C(3.05,.014,8,96),new t({color:F.cyan,transparent:!0,opacity:.55,toneMapped:!1}));We.rotation.x=Math.PI/2,We.position.y=-.2,O.add(We);let Ge=new x(new C(3.25,.007,6,96),new t({color:F.magenta,transparent:!0,opacity:.22,toneMapped:!1}));Ge.rotation.x=Math.PI/2,Ge.position.y=-.2,O.add(Ge);let Ke=new _;O.add(Ke);for(let e=0;e<8;e++){let n=e/8*Math.PI*2,r=new x(new u(.095,0),new t({color:e===2?F.amber:F.magenta,toneMapped:!1}));r.position.set(Math.cos(n)*3.05,.15,Math.sin(n)*3.05),Ke.add(r)}let qe=d?160:420,Je=new Float32Array(qe*3),Ye=new Float32Array(qe*3),Xe=new S(F.cyan),Ze=new S(F.magenta);for(let e=0;e<qe;e++){Je[e*3]=(Math.random()-.5)*18,Je[e*3+1]=(Math.random()-.5)*11,Je[e*3+2]=(Math.random()-.5)*15;let t=e%3==0?Ze:Xe;Ye[e*3]=t.r,Ye[e*3+1]=t.g,Ye[e*3+2]=t.b}let Qe=new ne;Qe.setAttribute(`position`,new ie(Je,3)),Qe.setAttribute(`color`,new ie(Ye,3));let $e=new ge(Qe,new n({size:.045,vertexColors:!0,transparent:!0,opacity:.7,blending:2}));v.add($e);let et=[],tt=[];function nt(e){let n=ze.find(t=>t.key===e),r=H[e]||H.KEY1,i=n?n.color:e===`LED`?F.magenta:F.cyan,a=n?new T(n.pin[0],.15,n.pin[2]):new T(1.36,.15,0),o=new x(new te(.1,12,12),new t({color:i,toneMapped:!1}));o.position.copy(a),o.add(A(i,.85,.8)),O.add(o),et.push({mesh:o,target:new T(0,.46,0),t:0});let s=new x(new C(.35,.018,8,48),new t({color:i,transparent:!0,opacity:.9,toneMapped:!1}));s.rotation.x=Math.PI/2,s.position.y=.46,O.add(s),tt.push({mesh:s,t:0}),r&&(r.cap.position.y=(e===`LED`?.2:.12)-.06,r.halo.material.opacity=1)}let Z={...I.hero,tint:new S(I.hero.tint)},rt=new T(...I.hero.pos),it=new T(...I.hero.look),Q=new S(I.hero.tint),at=new S,ot=new S(2780042),st=h,ct=I.hero.spin,$=0,lt=!1,ut=performance.now(),dt={x:0,y:0},ft=new S(F.magenta);function pt(e){let t=I[e];t&&(Z={...t,tint:new S(t.tint)},ct=t.spin)}function mt(e){let t=we[e];t&&(Z={...Z,pos:t.pos,look:t.look,tint:new S(t.tint)})}function ht(e){let t={focus:F.cyan,short:F.green,long:F.amber};t[e]&&(ft=new S(t[e]))}function gt(e){st=e,e||(ut=performance.now())}function _t(){y.aspect=window.innerWidth/window.innerHeight,y.updateProjectionMatrix(),m.setSize(window.innerWidth,window.innerHeight,!1),w?.setSize(window.innerWidth,window.innerHeight)}function vt(e){dt.x=(e.clientX/window.innerWidth-.5)*2,dt.y=(e.clientY/window.innerHeight-.5)*2}function yt(){lt=document.hidden,lt?(cancelAnimationFrame($),$=0):!$&&!st&&(ut=performance.now(),$=requestAnimationFrame(bt))}window.addEventListener(`resize`,_t,{passive:!0}),window.addEventListener(`pointermove`,vt,{passive:!0}),document.addEventListener(`visibilitychange`,yt);function bt(e){$=requestAnimationFrame(bt);let t=Math.min((e-ut)/1e3,.05);if(ut=e,st||lt)return;let n=e*.001;rt.lerp(new T(...Z.pos),1-Math.exp(-t*2.2)),it.lerp(new T(...Z.look),1-Math.exp(-t*2.2)),Q.lerp(Z.tint,1-Math.exp(-t*2)),y.position.set(rt.x+dt.x*.18,rt.y-dt.y*.12,rt.z),y.lookAt(it),O.rotation.y=Math.sin(n*ct*2.2)*.32,X.rotation.y-=t*.14,Ke.rotation.y+=t*.24,$e.rotation.y+=t*.01,L.rotation.y+=t*.55,L.rotation.x=Math.sin(n*.7)*.18,Pe.scale.setScalar(1+Math.sin(n*3.1)*.1),z[0].rotation.z+=t*.5,z[1].rotation.z-=t*.38,Ae.emissiveIntensity=.75+Math.sin(n*2.2)*.2,Ae.emissive.copy(Q),Me.material.color.copy(Q),Me.material.opacity=.22+Math.sin(n*2.2)*.06,Ne.color.copy(Q),R.material.color.copy(Q),de.color.copy(Q),fe.color.copy(Q).lerp(new S(F.magenta),.45),We.material.color.copy(Q),Ie.forEach((e,t)=>{e.material.opacity=.3+(Math.sin(n*2+t)+1)*.18});let r=n*14%64,i=new S(F.magenta);for(let e=0;e<64;e++){let t=Math.min(Math.abs(e-r),64-Math.abs(e-r)),n=Math.max(0,1-t/12);at.copy(ot).lerp(n>.45?i:Q,Math.max(n*.85,e%8==0?.35:0)),B.setColorAt(e,at)}B.instanceColor.needsUpdate=!0,Ve.forEach(e=>{let t=(n*.42+e.offset)%1;e.curve.getPointAt(t,e.mesh.position)}),G.color.lerp(ft,Math.min(1,t*3)),J.material.color.lerp(ft,Math.min(1,t*3)),Y.material.color.lerp(ft,Math.min(1,t*3)),Object.entries(H).forEach(([e,r],i)=>{let a=e===`LED`?.2:.12;r.cap.position.y+=(a-r.cap.position.y)*Math.min(1,t*8),r.halo.material.opacity+=((e===`LED`?.34:.24)-r.halo.material.opacity)*Math.min(1,t*4),e===`LED`&&r.cap.scale.setScalar(1+Math.sin(n*3+i)*.15)});for(let e=et.length-1;e>=0;e--){let n=et[e];n.t+=t*2.2,n.mesh.position.lerpVectors(n.mesh.userData.start??(n.mesh.userData.start=n.mesh.position.clone()),n.target,Math.min(n.t,1)),n.mesh.material.opacity=Math.max(0,1-n.t),n.t>=1&&(O.remove(n.mesh),n.mesh.traverse(e=>{e.isMesh&&e.geometry.dispose(),e.material&&e.material.dispose()}),et.splice(e,1),Ae.emissiveIntensity=1.5)}for(let e=tt.length-1;e>=0;e--){let n=tt[e];n.t+=t*1.8,n.mesh.scale.setScalar(1+n.t*4.5),n.mesh.material.opacity=Math.max(0,.9*(1-n.t)),n.t>=1&&(O.remove(n.mesh),n.mesh.geometry.dispose(),n.mesh.material.dispose(),tt.splice(e,1))}w?w.render():m.render(v,y)}return $=requestAnimationFrame(bt),{setPhase:pt,setFocus:mt,pulseSignal:nt,setPomodoroPhase:ht,setPaused:gt,isPaused:()=>st,dispose(){cancelAnimationFrame($),window.removeEventListener(`resize`,_t),window.removeEventListener(`pointermove`,vt),document.removeEventListener(`visibilitychange`,yt),w?.dispose(),m.dispose()}}}var Ae=[{title:`STEP 01 · 输入意图`,code:`> 用户：把这块 STM32 板子配置成番茄时钟

[EDA] 上传 .epro2 / 网表 + BOM
[parser] MCU  STM32G0B1RET6 @ 16 MHz
[parser] PINS PC0=LED, PA0/PD4/PD5=KEY
[parse]  hardware.yaml 已生成（0 conflicts）`,note:`设计真源：嘉立创原理图 / 网表 → 六层 YAML 契约`},{title:`STEP 02 · 可视化编排`,code:`[YAML] hardware.yaml  ·  LQFP64 引脚复用校验通过
[YAML] task.yaml       ·  + pomodoro_task (prio 5, stack 1024)
[YAML] bind.yaml       ·  PA0/PD4/PD5 EXTI → pomodoro_task
[YAML] components.yaml ·  + pomodoro (25 / 5 / 15 min)
[clock] HSI 16 MHz · FreeRTOS tick 1 kHz`,note:`图形编辑与文本编辑双向同步，冲突即时高亮`},{title:`STEP 03 · Luigi 自检与确认`,code:`[Luigi] run_validation → 6 层合并 + 交叉校验
        ✓ 0 CRITICAL · 0 ERROR · 0 WARNING
[Luigi] apply_workspace_config 提案已生成
[card]  待确认 · 应用工作区配置
        影响：覆盖 task/components/bind/params/pubsub
[card]  用户确认 → 已执行（支持撤销本次配置）`,note:`写操作全部经确认卡闸门，引擎校验通过后才落盘`},{title:`STEP 04 · 生成固件工程`,code:`$ parser.cli gen -i hardware.yaml -o pomodoro \\
    --task task.yaml --components components.yaml \\
    --bind bind.yaml --params params.yaml --pubsub pubsub.yaml

[OK] Three-layer merge complete
[OK] Bind cross-reference validation passed
[OK] Pydantic model validation passed
[OK] Generated 48 files · CMakeLists.txt · toolchain.cmake`,note:`内联 hw2c 引擎，Generate 后自动跳转应用内工程视图`},{title:`STEP 05 · 工程视图配置`,code:`[工程视图] src/main.c · pomodoro.c · event_mgr.c
[编译选项] -O2  -g3  -Wall -Wextra
[编译选项] HW2C_FLOAT_PRINTF=ON · --gc-sections
[宏定义]   USE_HAL_DRIVER · HCLK_FREQ=16000000
[导出]     pomodoro_project.zip（源码 + CMake 工程）`,note:`一级视图常驻，切换标签不丢失；修改仅写入导出的 ZIP`},{title:`STEP 06 · 编译 / 烧录 / 调试`,code:`$ cmake -B build -DCMAKE_TOOLCHAIN_FILE=toolchain.cmake
$ cmake --build build -j
[build] pomodoro.elf · pomodoro.bin · pomodoro.hex

[flash] dry-run → 回读对拍 → 写入 0x08000000
[debug] pyOCD gdbserver + GDB/MI · 断点 / 运行控制 / SSE 日志`,note:`烧录与在线调试由 HW2C_ENABLE_FLASH=1 显式开启`}],je=[{key:`focus`,label:`专注`,seconds:1500,color:`#22d3ee`},{key:`short`,label:`短休`,seconds:300,color:`#10b981`},{key:`long`,label:`长休`,seconds:900,color:`#f59e0b`}],Me={task:`# task.yaml — 由 Luigi 提案并确认
project:
  name: pomodoro
  version: "1.0.0"
event_task:
  name: event_task
  entry: vEventTask
  priority: 3
  stack_size: 1024
  queue_depth: 32
app_tasks:
  - name: pomodoro_task
    priority: 5
    stack_size: 1024
behavior:
  initial_state: IDLE
  states:
    - name: IDLE
      transitions:
        - event: BUTTON_SHORT_PRESS
          target: FOCUS
          actions: [ "publish pomodoro_state" ]`,components:`# components.yaml — 番茄时钟业务组件
components:
  - name: pomodoro
    type: PomodoroTimer
    config:
      work_ms: 1500000       # 25 min
      short_break_ms: 300000 # 5 min
      long_break_ms: 900000  # 15 min
      cycles_before_long_break: 4`,bind:`# bind.yaml — 按键中断 → FreeRTOS 任务
bindings:
  - source: PA0
    signal: EXTI_RISING
    event: KEY1_START_STOP
    target: pomodoro_task
  - source: PD4
    signal: EXTI_RISING
    event: KEY2_RESET
    target: pomodoro_task
  - source: PD5
    signal: EXTI_RISING
    event: WKUP_SKIP_PHASE
    target: pomodoro_task
  - source: pomodoro_task
    event: PHASE_CHANGED
    target: PC0`,params:`# params.yaml — 可调运行参数
params:
  work_ms: 1500000
  short_break_ms: 300000
  long_break_ms: 900000
  cycles_before_long_break: 4
  tick_ms: 500`,pubsub:`# pubsub.yaml — 发布订阅主题
topics:
  - name: pomodoro_state
    type: enum
    values: [IDLE, FOCUS, SHORT_BREAK, LONG_BREAK]
  - name: pomodoro_remaining
    type: uint32
    unit: ms`};function L(e){let t=e.confirmed!==!1,n=e.cancelled===!0,r=n?`<div class="dc-title cancelled">已取消 · 应用工作区配置</div>未执行任何操作，工作区保持不变。`:t?`<div class="dc-title">已执行 · 应用工作区配置</div>新增 <code>pomodoro_task</code>（prio 5 / stack 1024）、<code>pomodoro</code> 组件与三个按键绑定；hardware.yaml 保持不变。`:`<div class="dc-title pending">待确认 · 应用工作区配置</div>将覆盖 task / components / bind / params / pubsub.yaml 并重载模型；hardware.yaml 保持不变，支持「撤销本次配置」。`,i=n?`<div class="dc-actions"><button type="button" class="dc-btn" data-demo-card="reset">重新发起提案</button></div>`:t?`<div class="dc-done">✓ 已应用 5 层 YAML 并重载模型（0 个警告）</div>
         <div class="dc-next">当前固件状态：<code>${e.phaseLabel}</code> · 剩余 <code>${e.clock}</code> · <code>pomodoro_state=${e.topicState}</code> / <code>pomodoro_remaining=${e.remainingMs}</code> ms</div>
         <div class="dc-actions"><button type="button" class="dc-btn primary" data-demo-card="generate">下一步：生成固件 →</button><button type="button" class="dc-btn" data-demo-card="reset">撤销本次配置</button></div>`:`<div class="dc-actions"><button type="button" class="dc-btn primary" data-demo-card="confirm">确认执行</button><button type="button" class="dc-btn" data-demo-card="cancel">取消</button></div>`;return`
<div class="dialog-bubble user"><div class="who">你</div>把这块 STM32 板子配置成番茄时钟：25 分钟专注、5 分钟短休、4 轮后 15 分钟长休，KEY1 启停、KEY2 复位、WKUP 跳过阶段。</div>
<div class="dialog-bubble bot"><div class="who">Luigi</div>已读取工作区：PC0=LED，PA0 / PD4 / PD5 可用作 EXTI 按键。校验通过（5 个覆盖层 + hardware 合并，0 issue）。提交配置：</div>
<div class="dialog-card ${t&&!n?`done`:``}">
  ${r}
  ${i}
</div>`}var Ne=2*Math.PI*96;function Pe(e){let t=Math.max(0,Math.ceil(e));return`${String(Math.floor(t/60)).padStart(2,`0`)}:${String(t%60).padStart(2,`0`)}`}function Fe({stage:e,onPhaseChange:t}){let n={ring:document.getElementById(`timer-ring`),progress:document.getElementById(`ring-progress`),phase:document.getElementById(`timer-phase`),time:document.getElementById(`timer-time`),cycle:document.getElementById(`timer-cycle`),log:document.getElementById(`signal-log`),body:document.getElementById(`contract-body`),speed:document.getElementById(`demo-speed`),pause:document.getElementById(`demo-pause`),keys:[...document.querySelectorAll(`.hw-key`)],tabs:[...document.querySelectorAll(`.tab-row .tab`)]},r=0,i=1,a=je[0].seconds,o=!0,s=!1,c=Number(n.speed?.value||60),l=`luigi`,u=`pending`,d=-1;function f(){return je[r]}function p(){return[`FOCUS`,`SHORT_BREAK`,`LONG_BREAK`][r]}function ee(){let e=new Date;return[e.getHours(),e.getMinutes(),e.getSeconds()].map(e=>String(e).padStart(2,`0`)).join(`:`)}function m(e){if(!n.log)return;let t=document.createElement(`div`);for(t.innerHTML=`<b>[${ee()}]</b> ${e}`,n.log.prepend(t);n.log.children.length>6;)n.log.lastElementChild.remove()}function te(){if(n.body)if(l===`luigi`)n.body.innerHTML=L({confirmed:u===`done`,cancelled:u===`cancelled`,phaseLabel:f().label,clock:Pe(a),topicState:p(),remainingMs:Math.round(a*1e3)}),n.body.querySelectorAll(`[data-demo-card]`).forEach(t=>{t.addEventListener(`click`,()=>{let n=t.dataset.demoCard;n===`confirm`?(u=`done`,m(`[Luigi] 确认卡已确认 → 已应用 5 层 YAML，引擎校验 0 issue`),e?.pulseSignal(`LED`)):n===`cancel`?(u=`cancelled`,m(`[Luigi] 确认卡已取消 → 未执行任何操作`)):n===`reset`?(u=`pending`,m(`[Luigi] 重新发起 apply_workspace_config 提案`)):n===`generate`&&(m(`[Generate] 调用 hw2c gen → 工程视图已打开（可配置编译选项并导出）`),document.getElementById(`project`)?.scrollIntoView({behavior:`smooth`})),h(!0)})});else{let e=(Me[l]||``).replace(/&/g,`&amp;`).replace(/</g,`&lt;`);n.body.innerHTML=`<pre><code>${e}</code></pre>`}}function h(e=!1){let r=f(),o=Math.ceil(a);!e&&o===d||(d=o,n.time&&(n.time.textContent=Pe(a)),n.phase&&(n.phase.textContent=r.label),n.cycle&&(n.cycle.textContent=`第 ${i} / 4 轮`),n.ring&&(n.ring.dataset.phase=r.key),n.progress&&(n.progress.style.strokeDasharray=String(Ne),n.progress.style.strokeDashoffset=String(Ne*(1-a/r.seconds))),t&&t(r.key),te())}function ne(t){r===0?i>=4?(r=2,i=1):r=1:(r=0,t===`WKUP`&&r===0&&(i=Math.min(i+1,4))),a=f().seconds,m(`${t} → EXTI → pomodoro_task → publish pomodoro_state=${p()} · remaining=${Math.round(a*1e3)}ms`),e&&e.pulseSignal(`LED`),h(!0)}function g(t){e?.pulseSignal(t);let r=n.keys.find(e=>e.dataset.key===t);r&&(r.classList.add(`pressed`),setTimeout(()=>r.classList.remove(`pressed`),220)),t===`KEY1`?(o=!o,m(`KEY1(PA0) ↓ → EXTI_RISING → pomodoro_task → ${o?`START`:`PAUSE`} · pomodoro_state=${o?p():`IDLE`}`)):t===`KEY2`?(a=f().seconds,m(`KEY2(PD4) ↓ → EXTI_RISING → pomodoro_task → RESET · pomodoro_remaining=${Math.round(a*1e3)}ms`)):t===`WKUP`&&(m(`WKUP(PD5) ↓ → EXTI_RISING → pomodoro_task → SKIP_PHASE`),ne(`WKUP`)),h(!0)}n.keys.forEach(e=>e.addEventListener(`click`,()=>g(e.dataset.key))),n.tabs.forEach(e=>e.addEventListener(`click`,()=>{l=e.dataset.layer,n.tabs.forEach(t=>{let n=t===e;t.classList.toggle(`active`,n),t.setAttribute(`aria-selected`,String(n))}),te()})),n.speed?.addEventListener(`change`,()=>{c=Number(n.speed.value)}),n.pause?.addEventListener(`click`,()=>{s=!s,n.pause.textContent=s?`继续演示`:`暂停演示`}),m(`固件启动 · pomodoro_task 就绪 · 主题 pomodoro_state / pomodoro_remaining 已发布`),h(!0);let _=performance.now();function v(e){requestAnimationFrame(v);let t=Math.min((e-_)/1e3,.25);_=e,!(s||!o)&&(a-=t*c,a<=0?ne(`TICK`):h())}return requestAnimationFrame(v),{pressKey:g,isPaused:()=>s}}var R=ke(document.getElementById(`stage`)),z=document.getElementById(`webgl-notice`);document.body.classList.contains(`no-webgl`)&&z&&(z.hidden=!1);var Ie=new IntersectionObserver(e=>{e.forEach(e=>{e.isIntersecting&&(e.target.classList.add(`in`),Ie.unobserve(e.target))})},{threshold:.12,rootMargin:`0px 0px -40px 0px`});document.querySelectorAll(`.reveal`).forEach(e=>Ie.observe(e)),document.querySelectorAll(`.hero .reveal`).forEach(e=>e.classList.add(`in`));var B=[...document.querySelectorAll(`section[data-phase]`)],V=new IntersectionObserver(e=>{let t=null;for(let n of e)n.isIntersecting&&(!t||n.intersectionRatio>t.intersectionRatio)&&(t=n);t&&R.setPhase(t.target.dataset.phase)},{threshold:[.15,.35,.55,.75]});B.forEach(e=>V.observe(e));var Le={pins:`当前视角：LQFP64 引脚矩阵`,tasks:`当前视角：FreeRTOS 任务环`,luigi:`当前视角：Luigi 校验与确认闸门`,project:`当前视角：CMake 固件工程`,eda:`当前视角：EDA 原理图导入`,debug:`当前视角：GDB/MI 调试通道`},Re=document.getElementById(`focus-badge`),ze=[...document.querySelectorAll(`.feature-card`)];ze.forEach(e=>e.addEventListener(`click`,()=>{ze.forEach(t=>t.classList.toggle(`active`,t===e)),R.setFocus(e.dataset.focus),Re&&(Re.textContent=Le[e.dataset.focus]||`当前视角：芯片总览`)}));var H=[...document.querySelectorAll(`.flow-step`)],Be=document.getElementById(`flow-console-title`),Ve=document.getElementById(`flow-console-code`),U=document.getElementById(`flow-console-note`);function He(e){let t=Ae[e];if(!t)return;H.forEach(t=>t.classList.toggle(`active`,Number(t.dataset.step)===e)),Be&&(Be.textContent=t.title),Ve&&(Ve.textContent=t.code),U&&(U.textContent=t.note);let n=[`hero`,`eda`,`luigi`,`flow`,`project`,`debug`][e];R.setPhase(n)}H.forEach(e=>e.addEventListener(`click`,()=>He(Number(e.dataset.step)))),He(0),Fe({stage:R,onPhaseChange:e=>R.setPomodoroPhase?.(e)});var W=document.getElementById(`motion-toggle`),G=W?.querySelector(`.pause-glyph`),K=R.isPaused?.()??!1;function q(){document.body.classList.toggle(`paused`,K),R.setPaused(K),W&&(W.setAttribute(`aria-label`,K?`恢复 3D 动效`:`暂停 3D 动效`),W.setAttribute(`aria-pressed`,String(K))),G&&(G.textContent=K?`▶`:`❚❚`)}W?.addEventListener(`click`,()=>{K=!K,q()}),q();var J=document.getElementById(`nav-toggle`),Y=document.getElementById(`topnav-mobile`),X=document.getElementById(`mobile-backdrop`);function Ue(){Y&&(Y.hidden=!0,X&&(X.hidden=!0),J?.setAttribute(`aria-expanded`,`false`),J?.setAttribute(`aria-label`,`展开菜单`),J.textContent=`☰`)}J?.addEventListener(`click`,()=>{let e=Y.hidden;Y.hidden=!e,X&&(X.hidden=!e),J.setAttribute(`aria-expanded`,String(e)),J.setAttribute(`aria-label`,e?`收起菜单`:`展开菜单`),J.textContent=e?`×`:`☰`}),X?.addEventListener(`click`,Ue),document.addEventListener(`click`,e=>{!Y||Y.hidden||!Y.contains(e.target)&&!J?.contains(e.target)&&Ue()}),document.addEventListener(`keydown`,e=>{e.key===`Escape`&&Ue()}),Y?.querySelectorAll(`a`).forEach(e=>e.addEventListener(`click`,Ue));